"""Structured install results with Brief/Detailed and A/B layouts."""

from dataclasses import dataclass

from .screen import ANSI, paint


LAYOUTS = ("A: Table", "B: Status")
VIEWS = ("Brief", "Detailed")


@dataclass(frozen=True)
class ItemOutcome:
    name: str
    succeeded: bool
    note: str = ""


@dataclass(frozen=True)
class GroupResult:
    name: str
    items: tuple[ItemOutcome, ...] = ()
    catalog_error: str = ""

    @property
    def ok_items(self):
        return [item for item in self.items if item.succeeded]

    @property
    def failed_items(self):
        return [item for item in self.items if not item.succeeded]

    @property
    def has_failure(self):
        return bool(self.catalog_error or self.failed_items)

    @property
    def has_success(self):
        return bool(self.ok_items)

    @property
    def status(self):
        if self.has_failure and self.has_success:
            return "partial"
        if self.has_failure:
            return "failed"
        return "ok"


@dataclass(frozen=True)
class InstallReport:
    subtitle: str
    groups: tuple[GroupResult, ...]
    notice: str = ""
    group_heading: str = "Repository"
    group_unit: tuple[str, str] = ("repository", "repositories")
    group_short: str = "repos"
    item_unit: tuple[str, str] = ("skill", "skills")


@dataclass(frozen=True)
class FailedItem:
    group: str
    item: str | None = None
    reason: str = ""

    @property
    def label(self):
        if self.item is None:
            return f"{self.group} (catalog)"
        return f"{self.group} / {self.item}"


def failed_items(report):
    """Collect all failed entries uniformly (catalog errors and failed items)."""
    items = []
    for group in report.groups:
        if group.catalog_error:
            items.append(FailedItem(group.name, reason=group.catalog_error))
            continue
        for item in group.failed_items:
            items.append(
                FailedItem(
                    group.name,
                    item.name,
                    item.note or "install failed",
                )
            )
    return items


def has_failures(report):
    return any(group.has_failure for group in report.groups)


def merge_retry_report(report, retried_groups, notice=""):
    """Merge retried group results back into an existing install report."""
    merged = []
    for group in report.groups:
        update = retried_groups.get(group.name)
        if update is None:
            merged.append(group)
            continue
        if group.catalog_error:
            merged.append(update)
            continue
        by_name = {item.name: item for item in update.items}
        seen = {item.name for item in group.items}
        items = [by_name.get(item.name, item) for item in group.items]
        items.extend(item for item in update.items if item.name not in seen)
        merged.append(GroupResult(group.name, tuple(items)))
    return InstallReport(
        subtitle=report.subtitle,
        groups=tuple(merged),
        notice=notice,
        group_heading=report.group_heading,
        group_unit=report.group_unit,
        group_short=report.group_short,
        item_unit=report.item_unit,
    )


def finalize_retry_report(report, retried_groups, retry_round, extra_notice=""):
    """Merge retry outcomes and compute a summary notice for the report."""
    merged = merge_retry_report(report, retried_groups)
    recovered = sum(
        len(group.ok_items)
        for group in retried_groups.values()
        if not group.catalog_error
    )
    still_failed = sum(
        1 if group.catalog_error else len(group.failed_items)
        for group in retried_groups.values()
    )
    remaining = len(failed_items(merged))
    if remaining == 0:
        notice = (
            f"Retry #{retry_round}: {plural(recovered, 'item')} succeeded — "
            "all failures resolved."
        )
    else:
        notice = (
            f"Retry #{retry_round}: {recovered} succeeded, "
            f"{still_failed} failed ({remaining} remaining)."
        )
    if extra_notice:
        notice = f"{notice} · {extra_notice}"
    return InstallReport(
        subtitle=merged.subtitle,
        groups=merged.groups,
        notice=notice,
        group_heading=merged.group_heading,
        group_unit=merged.group_unit,
        group_short=merged.group_short,
        item_unit=merged.item_unit,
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
    ok_items = sum(len(group.ok_items) for group in report.groups)
    fail_items = sum(len(group.failed_items) for group in report.groups)
    catalog_errors = sum(bool(group.catalog_error) for group in report.groups)
    ok_groups = sum(group.has_success for group in report.groups)
    fail_groups = sum(group.has_failure for group in report.groups)
    return ok_items, fail_items, catalog_errors, ok_groups, fail_groups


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


def group_failure_reason(group):
    if group.catalog_error:
        return group.catalog_error
    reasons = list(
        dict.fromkeys(item.note for item in group.failed_items if item.note)
    )
    if len(reasons) == 1:
        return reasons[0]
    return f"{len(reasons)} errors" if reasons else "install failed"


def status_failed_group(group, brief, item_unit):
    singular, plural_word = item_unit
    if brief:
        if group.catalog_error:
            count = "catalog unavailable"
        elif group.has_success:
            count = (
                f"{len(group.failed_items)}/{len(group.items)} {plural_word}"
            )
        else:
            count = plural(len(group.failed_items), singular, plural_word)
        return [
            f"  {paint('1;31', '✗')} {paint('1', group.name)}"
            f"  {paint('2', f'({count})')}  — {group_failure_reason(group)}"
        ]
    if group.catalog_error:
        return [
            f"  {paint('1;33', group.name)}",
            f"    {paint('1;31', '✗')} Catalog unavailable"
            f"  {paint('2', '—')} {group.catalog_error}",
        ]
    rows = [
        f"  {paint('1;33', group.name)}"
        f" {paint('2', f'({len(group.failed_items)} failed)')}"
    ]
    for item in group.failed_items:
        reason = f"  {paint('2', '—')} {item.note}" if item.note else ""
        rows.append(f"    {paint('1;31', '✗')} {paint('1', item.name)}{reason}")
    return rows


def status_succeeded_group(group, brief, item_unit):
    singular, plural_word = item_unit
    if brief:
        count = (
            f"{len(group.ok_items)}/{len(group.items)} {plural_word}"
            if group.has_failure
            else plural(len(group.ok_items), singular, plural_word)
        )
        return [
            f"  {paint('1;32', '✓')} {paint('1', group.name)}"
            f"  {paint('2', f'({count})')}"
        ]
    rows = [
        f"  {paint('1;33', group.name)} {paint('2', f'({len(group.ok_items)})')}"
    ]
    digits = len(str(len(group.ok_items)))
    for number, item in enumerate(group.ok_items, 1):
        note = f"  {paint('33', f'({item.note})')}" if item.note else ""
        rows.append(f"    {number:>{digits}}. {paint('1', item.name)}{note}")
    return rows


def render_status(report, view_index, _width):
    """Status Buckets: Failed section first, then Succeeded, grouped by source."""
    brief = view_index == 0
    ok_items, fail_items, catalog_errors, ok_groups, fail_groups = totals(
        report
    )
    summary_parts = [
        paint("1;32" if ok_items else "2", f"{ok_items} succeeded"),
        paint(
            "1;31" if (fail_items or catalog_errors) else "2",
            f"{fail_items} failed",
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
        paint("2", report.subtitle),
    ]
    if report.notice:
        lines.append(paint("33", report.notice))

    group_singular, group_plural = report.group_unit
    sections = (
        (
            [group for group in report.groups if group.has_failure],
            "1;31",
            f"Failed · {plural(fail_groups, group_singular, group_plural)}",
            status_failed_group,
        ),
        (
            [group for group in report.groups if group.has_success],
            "1;32",
            f"Succeeded · {plural(ok_groups, group_singular, group_plural)}",
            status_succeeded_group,
        ),
    )
    for groups, color, heading, format_group in sections:
        if not groups:
            continue
        lines.extend(["", paint(color, heading)])
        for index, group in enumerate(groups):
            if index and not brief:
                lines.append("")
            lines.extend(format_group(group, brief, report.item_unit))
    return lines


def table_brief(report, width):
    group_col = max(
        16,
        len(report.group_heading),
        *(len(group.name) for group in report.groups),
    )
    header = (
        f"{report.group_heading:<{group_col}}  "
        f"{'Status':<9}  {'OK':>3}  {'Fail':>4}  Note"
    )
    lines = [
        paint("1;36", header),
        paint("2", "─" * min(max(52, width), group_col + 44)),
    ]
    status_badges = {
        "ok": ("1;32", "✓ OK"),
        "partial": ("1;33", "! PARTIAL"),
        "failed": ("1;31", "✗ FAIL"),
    }
    for group in report.groups:
        color, text = status_badges[group.status]
        badge = paint(color, f"{text:<9}")
        note = "" if group.status == "ok" else group_failure_reason(group)
        ok_str = "-" if group.catalog_error else str(len(group.ok_items))
        fail_str = (
            "cat" if group.catalog_error else str(len(group.failed_items))
        )
        ok_cell = paint("32" if group.ok_items else "2", f"{ok_str:>3}")
        fail_cell = paint(
            "1;31" if group.has_failure else "2", f"{fail_str:>4}"
        )
        lines.append(
            f"{paint('1', f'{group.name:<{group_col}}')}  {badge}"
            f"  {ok_cell}  {fail_cell}  {paint('2', note)}"
        )
    return lines


def table_group_badge(group):
    if group.catalog_error:
        return paint("1;31", "[✗ catalog unavailable]")
    if group.status == "ok":
        return paint("1;32", f"[✓ {len(group.ok_items)}/{len(group.items)}]")
    if group.status == "partial":
        return paint(
            "1;33",
            f"[! {len(group.ok_items)}/{len(group.items)} · {len(group.failed_items)} failed]",
        )
    return paint("1;31", f"[✗ 0/{len(group.items)} failed]")


def table_detailed(report, width):
    lines = []
    for index, group in enumerate(report.groups):
        if index:
            lines.append("")
        lines.append(
            f"{paint('1;36', '▸')} {paint('1', group.name)}  {table_group_badge(group)}"
        )
        if group.catalog_error:
            lines.append(f"  {paint('1;31', '✗')} {group.catalog_error}")
            continue
        for item in group.failed_items:
            detail = f"  {paint('2', '→')} {item.note}" if item.note else ""
            lines.append(
                f"  {paint('1;31', '✗')} {paint('1', item.name)}{detail}"
            )
        if group.ok_items:
            names = [item.name for item in group.ok_items]
            wrapped = wrap_tokens(names, "  ", width, prefix="✓ ")
            for row_index, row in enumerate(wrapped):
                lines.append(
                    f"  {paint('32', '✓')} {row.lstrip().removeprefix('✓ ')}"
                    if row_index == 0
                    else row
                )
            lines.extend(
                f"    {paint('33', '~')} {item.name}: {paint('2', item.note)}"
                for item in group.ok_items
                if item.note
            )
    return lines


def render_table(report, view_index, width):
    """Dashboard: table in Brief, compact per-group cards in Detailed."""
    ok_items, fail_items, catalog_errors, _, _ = totals(report)
    clean_groups = sum(group.status == "ok" for group in report.groups)
    total_items = ok_items + fail_items
    _, item_plural = report.item_unit

    summary = (
        f"{paint('1;32' if ok_items else '2', f'{ok_items}/{total_items} {item_plural}')}"
        f"  ·  {clean_groups}/{len(report.groups)} {report.group_short} clean"
    )
    if catalog_errors:
        summary += f"  ·  {paint('1;33', f'{catalog_errors} catalog err')}"

    header = [
        mode_bar(view_index, 0),
        "",
        summary,
        paint("2", report.subtitle),
    ]
    if report.notice:
        header.append(paint("33", report.notice))
    header.append("")

    if not report.groups:
        return [*header, "No installation results."]
    body = (
        table_brief(report, width)
        if view_index == 0
        else table_detailed(report, width)
    )
    return [*header, *body]


def render_install_results(report, view_index, layout_index, width):
    renderers = (render_table, render_status)
    return renderers[layout_index](report, view_index, width)
