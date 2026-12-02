"""Structured Skill install results with Brief/Detailed and A/B layouts."""

from dataclasses import dataclass

from .screen import ANSI, paint


LAYOUTS = ("A: Table", "B: Status")
VIEWS = ("Brief", "Detailed")


@dataclass(frozen=True)
class SkillOutcome:
    name: str
    succeeded: bool
    note: str = ""


@dataclass(frozen=True)
class RepoResult:
    repository: str
    skills: tuple[SkillOutcome, ...] = ()
    catalog_error: str = ""

    @property
    def ok_skills(self):
        return [skill for skill in self.skills if skill.succeeded]

    @property
    def failed_skills(self):
        return [skill for skill in self.skills if not skill.succeeded]

    @property
    def has_failure(self):
        return bool(self.catalog_error or self.failed_skills)

    @property
    def has_success(self):
        return bool(self.ok_skills)

    @property
    def status(self):
        if self.has_failure and self.has_success:
            return "partial"
        if self.has_failure:
            return "failed"
        return "ok"


@dataclass(frozen=True)
class SkillInstallReport:
    scope: str
    agents: tuple[str, ...]
    repos: tuple[RepoResult, ...]
    notice: str = ""


@dataclass(frozen=True)
class FailedItem:
    repository: str
    skill: str | None = None
    reason: str = ""

    @property
    def label(self):
        if self.skill is None:
            return f"{self.repository} (catalog)"
        return f"{self.repository} / {self.skill}"


def failed_items(report):
    """Collect all failed entries uniformly (catalog errors and failed skills)."""
    items = []
    for repo in report.repos:
        if repo.catalog_error:
            items.append(FailedItem(repo.repository, reason=repo.catalog_error))
            continue
        for skill in repo.failed_skills:
            items.append(
                FailedItem(
                    repo.repository,
                    skill.name,
                    skill.note or "install failed",
                )
            )
    return items


def has_failures(report):
    return any(repo.has_failure for repo in report.repos)


def merge_retry_report(report, retried_repos, notice=""):
    """Merge retried repo results back into an existing install report."""
    merged = []
    for repo in report.repos:
        update = retried_repos.get(repo.repository)
        if update is None:
            merged.append(repo)
            continue
        if repo.catalog_error:
            merged.append(update)
            continue
        by_name = {skill.name: skill for skill in update.skills}
        seen = {skill.name for skill in repo.skills}
        skills = [by_name.get(skill.name, skill) for skill in repo.skills]
        skills.extend(
            skill for skill in update.skills if skill.name not in seen
        )
        merged.append(RepoResult(repo.repository, tuple(skills)))
    return SkillInstallReport(
        scope=report.scope,
        agents=report.agents,
        repos=tuple(merged),
        notice=notice,
    )


def results_actions(report, *, retried=False):
    count = len(failed_items(report))
    if count:
        return (
            f"{paint('1;96', f'▸ [r] Retry all ({count})')}"
            f"    {paint('1', '[p] Pick failed…')}"
            f"    {paint('2', '[Enter] Done')}"
        )
    if retried:
        return (
            f"{paint('1;32', '✓ No failed items')}"
            f"    {paint('1;96', '▸ [Enter] Done')}"
        )
    return None


def results_hints(report):
    return ("r Retry all", "p Pick") if has_failures(report) else ()


def picker_labels(items):
    return [
        f"{paint('1', item.label)}  {paint('2', f'— {item.reason}')}"
        if item.reason
        else paint("1", item.label)
        for item in items
    ]


def extract_error_reason(error, output_lines):
    for line in reversed(output_lines):
        cleaned = ANSI.sub("", line).strip()
        cleaned = cleaned.lstrip("│┃├└┌┐┘─━◇◆■▲●○• ").strip()
        if not cleaned or cleaned.startswith(("==>", "FAIL ")):
            continue
        return cleaned[:120] + ("..." if len(cleaned) > 120 else "")
    returncode = getattr(error, "returncode", None)
    if returncode is not None:
        return f"exit status {returncode}"
    return str(error) if error is not None else "install failed"


def totals(report):
    ok_skills = sum(len(repo.ok_skills) for repo in report.repos)
    fail_skills = sum(len(repo.failed_skills) for repo in report.repos)
    catalog_errors = sum(bool(repo.catalog_error) for repo in report.repos)
    ok_repos = sum(repo.has_success for repo in report.repos)
    fail_repos = sum(repo.has_failure for repo in report.repos)
    return ok_skills, fail_skills, catalog_errors, ok_repos, fail_repos


def plural(count, singular, plural_word=None):
    word = plural_word or f"{singular}s"
    return f"{count} {singular if count == 1 else word}"


def mode_bar(view_index, layout_index):
    view_pills = [
        paint("1;30;47", f" {name} ")
        if index == view_index
        else paint("2", f" {name} ")
        for index, name in enumerate(VIEWS)
    ]
    layout_pills = [
        paint("1;30;46", f" {name} ")
        if index == layout_index
        else paint("2", f" {name} ")
        for index, name in enumerate(LAYOUTS)
    ]
    return (
        f"{' '.join(view_pills)} {paint('2', '(← →)')}"
        f"  {paint('2', '│')}  "
        f"{' '.join(layout_pills)} {paint('2', '(Tab)')}"
    )


def wrap_tokens(tokens, indent, width, prefix=""):
    limit = max(24, width)
    lines = []
    current = f"{indent}{prefix}"
    used = len(indent) + len(prefix)
    cont_indent = " " * (len(indent) + len(prefix))
    for index, token in enumerate(tokens):
        sep = ", " if index < len(tokens) - 1 else ""
        piece = token + sep
        if used > len(cont_indent) and used + len(piece) > limit:
            lines.append(current.rstrip())
            current = f"{cont_indent}{piece}"
            used = len(cont_indent) + len(piece)
        else:
            current += piece
            used += len(piece)
    if current.strip():
        lines.append(current.rstrip())
    return lines


def repo_failure_reason(repo):
    if repo.catalog_error:
        return repo.catalog_error
    reasons = list(
        dict.fromkeys(skill.note for skill in repo.failed_skills if skill.note)
    )
    if len(reasons) == 1:
        return reasons[0]
    return f"{len(reasons)} errors" if reasons else "install failed"


def status_failed_repo(repo, brief):
    if brief:
        if repo.catalog_error:
            count = "catalog unavailable"
        elif repo.has_success:
            count = f"{len(repo.failed_skills)}/{len(repo.skills)} skills"
        else:
            count = plural(len(repo.failed_skills), "skill")
        return [
            f"  {paint('1;31', '✗')} {paint('1', repo.repository)}"
            f"  {paint('2', f'({count})')}  — {repo_failure_reason(repo)}"
        ]
    if repo.catalog_error:
        return [
            f"  {paint('1;33', repo.repository)}",
            f"    {paint('1;31', '✗')} Catalog unavailable"
            f"  {paint('2', '—')} {repo.catalog_error}",
        ]
    rows = [
        f"  {paint('1;33', repo.repository)}"
        f" {paint('2', f'({len(repo.failed_skills)} failed)')}"
    ]
    for skill in repo.failed_skills:
        reason = f"  {paint('2', '—')} {skill.note}" if skill.note else ""
        rows.append(
            f"    {paint('1;31', '✗')} {paint('1', skill.name)}{reason}"
        )
    return rows


def status_succeeded_repo(repo, brief):
    if brief:
        count = (
            f"{len(repo.ok_skills)}/{len(repo.skills)} skills"
            if repo.has_failure
            else plural(len(repo.ok_skills), "skill")
        )
        return [
            f"  {paint('1;32', '✓')} {paint('1', repo.repository)}"
            f"  {paint('2', f'({count})')}"
        ]
    rows = [
        f"  {paint('1;33', repo.repository)}"
        f" {paint('2', f'({len(repo.ok_skills)})')}"
    ]
    digits = len(str(len(repo.ok_skills)))
    for number, skill in enumerate(repo.ok_skills, 1):
        note = f"  {paint('33', f'({skill.note})')}" if skill.note else ""
        rows.append(f"    {number:>{digits}}. {paint('1', skill.name)}{note}")
    return rows


def render_status(report, view_index, _width):
    """Status Buckets: Failed section first, then Succeeded, grouped by repo."""
    brief = view_index == 0
    ok_skills, fail_skills, catalog_errors, ok_repos, fail_repos = totals(
        report
    )
    summary_parts = [
        paint("1;32" if ok_skills else "2", f"{ok_skills} succeeded"),
        paint(
            "1;31" if (fail_skills or catalog_errors) else "2",
            f"{fail_skills} failed",
        ),
    ]
    if catalog_errors:
        summary_parts.append(
            paint("1;33", f"{plural(catalog_errors, 'catalog')} unavailable")
        )
    lines = [
        mode_bar(view_index, 1),
        "",
        f"Results: {', '.join(summary_parts)}",
        paint("2", f"{report.scope} · {', '.join(report.agents)}"),
    ]
    if report.notice:
        lines.append(paint("33", report.notice))

    sections = (
        (
            [repo for repo in report.repos if repo.has_failure],
            "1;31",
            f"Failed · {plural(fail_repos, 'repository', 'repositories')}",
            status_failed_repo,
        ),
        (
            [repo for repo in report.repos if repo.has_success],
            "1;32",
            f"Succeeded · {plural(ok_repos, 'repository', 'repositories')}",
            status_succeeded_repo,
        ),
    )
    for repos, color, heading, format_repo in sections:
        if not repos:
            continue
        lines.extend(["", paint(color, heading)])
        for index, repo in enumerate(repos):
            if index and not brief:
                lines.append("")
            lines.extend(format_repo(repo, brief))
    return lines


def table_brief(report, width):
    repo_col = max(16, *(len(repo.repository) for repo in report.repos))
    header = f"{'Repository':<{repo_col}}  {'Status':<9}  {'OK':>3}  {'Fail':>4}  Note"
    lines = [
        paint("1;36", header),
        paint("2", "─" * min(max(52, width), repo_col + 44)),
    ]
    status_badges = {
        "ok": ("1;32", "✓ OK"),
        "partial": ("1;33", "! PARTIAL"),
        "failed": ("1;31", "✗ FAIL"),
    }
    for repo in report.repos:
        color, text = status_badges[repo.status]
        badge = paint(color, f"{text:<9}")
        note = "" if repo.status == "ok" else repo_failure_reason(repo)
        ok_str = "-" if repo.catalog_error else str(len(repo.ok_skills))
        fail_str = "cat" if repo.catalog_error else str(len(repo.failed_skills))
        ok_cell = paint("32" if repo.ok_skills else "2", f"{ok_str:>3}")
        fail_cell = paint("1;31" if repo.has_failure else "2", f"{fail_str:>4}")
        lines.append(
            f"{paint('1', f'{repo.repository:<{repo_col}}')}  {badge}"
            f"  {ok_cell}  {fail_cell}  {paint('2', note)}"
        )
    return lines


def table_repo_badge(repo):
    if repo.catalog_error:
        return paint("1;31", "[✗ catalog unavailable]")
    if repo.status == "ok":
        return paint("1;32", f"[✓ {len(repo.ok_skills)}/{len(repo.skills)}]")
    if repo.status == "partial":
        return paint(
            "1;33",
            f"[! {len(repo.ok_skills)}/{len(repo.skills)} · {len(repo.failed_skills)} failed]",
        )
    return paint("1;31", f"[✗ 0/{len(repo.skills)} failed]")


def table_detailed(report, width):
    lines = []
    for index, repo in enumerate(report.repos):
        if index:
            lines.append("")
        lines.append(
            f"{paint('1;36', '▸')} {paint('1', repo.repository)}  {table_repo_badge(repo)}"
        )
        if repo.catalog_error:
            lines.append(f"  {paint('1;31', '✗')} {repo.catalog_error}")
            continue
        for skill in repo.failed_skills:
            detail = f"  {paint('2', '→')} {skill.note}" if skill.note else ""
            lines.append(
                f"  {paint('1;31', '✗')} {paint('1', skill.name)}{detail}"
            )
        if repo.ok_skills:
            names = [skill.name for skill in repo.ok_skills]
            wrapped = wrap_tokens(names, "  ", width, prefix="✓ ")
            for row_index, row in enumerate(wrapped):
                lines.append(
                    f"  {paint('32', '✓')} {row.lstrip().removeprefix('✓ ')}"
                    if row_index == 0
                    else row
                )
            lines.extend(
                f"    {paint('33', '~')} {skill.name}: {paint('2', skill.note)}"
                for skill in repo.ok_skills
                if skill.note
            )
    return lines


def render_table(report, view_index, width):
    """Repo Dashboard: table in Brief, compact per-repo cards in Detailed."""
    ok_skills, fail_skills, catalog_errors, _, _ = totals(report)
    clean_repos = sum(repo.status == "ok" for repo in report.repos)
    total_skills = ok_skills + fail_skills

    summary = (
        f"{paint('1;32' if ok_skills else '2', f'{ok_skills}/{total_skills} skills')}"
        f"  ·  {clean_repos}/{len(report.repos)} repos clean"
    )
    if catalog_errors:
        summary += f"  ·  {paint('1;33', f'{catalog_errors} catalog err')}"

    header = [
        mode_bar(view_index, 0),
        "",
        summary,
        paint("2", f"{report.scope} · {', '.join(report.agents)}"),
    ]
    if report.notice:
        header.append(paint("33", report.notice))
    header.append("")

    if not report.repos:
        return [*header, "No installation results."]
    body = (
        table_brief(report, width)
        if view_index == 0
        else table_detailed(report, width)
    )
    return [*header, *body]


def render_skill_results(report, view_index, layout_index, width):
    renderers = (render_table, render_status)
    return renderers[layout_index](report, view_index, width)
