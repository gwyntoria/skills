"""Install or uninstall Codex pets from the Pet menu."""

from subprocess import CalledProcessError

from content.pets import (
    pets_home,
    scan_pets,
    remove_pet,
    install_pet,
    available_pets,
)
from content.paths import display

from .screen import Back


def manage_pets(session):
    screen = session.screen
    choice = 0
    while True:
        choice = screen.choose(
            "Codex Pets", ["Install", "Uninstall", "Back"], choice
        )
        if choice == 2:
            return
        try:
            change_pets(session, install=choice == 0)
            return
        except Back:
            continue


def change_pets(session, *, install):
    screen = session.screen
    action = "Install" if install else "Uninstall"
    title = f"{action} Codex Pets"
    root = pets_home(session.home)
    installed = scan_pets(root)
    pets = installed
    if install:
        pets = available_pets(session.catalogs.work)
    if not pets:
        session.page(
            title, ["No pets available." if install else "No installed pets."]
        )
        return

    existing = {pet.id: pet for pet in installed}
    if install and (
        len(existing) != len(installed)
        or len({p.id for p in pets}) != len(pets)
    ):
        raise ValueError(
            "Duplicate pet IDs. Resolve duplicates before installing."
        )
    chosen = select_pets(screen, title, pets, existing, root, install)
    results = []
    failed = False
    for pet in chosen:
        try:
            if install:
                install_pet(pet, root, existing.get(pet.id))
            else:
                remove_pet(pet)
            results.append(f"{action}ed  {pet.id}")
        except (OSError, ValueError, CalledProcessError) as error:
            failed = True
            results.append(f"Failed  {pet.id}: {error}")
    session.page(title, results, failed=failed)


def select_pets(screen, title, pets, existing, root, install):
    labels = []
    for pet in pets:
        name = display(pet.name)
        if pet.name != pet.id:
            name += f" ({pet.id})"
        status = "    Installed" if install and pet.id in existing else ""
        if not install and pet.directory.name != pet.id:
            status = f"    {display(pet.directory.name)}"
        labels.append(f"{name}    {display(pet.description)}{status}")

    selected = set()
    while True:
        chosen = [pets[i] for i in screen.multi(title, labels, selected)]
        if not chosen:
            raise Back
        plan = pet_plan(chosen, existing, root, install)
        destructive = not install or any(pet.id in existing for pet in chosen)
        if destructive:
            plan.append("Entire directories will be removed without backup.")
        try:
            if screen.confirm(
                f"Execution plan / {title}",
                plan,
                action="Install" if install else "Uninstall",
                destructive=destructive,
            ):
                return chosen
        except Back:
            continue


def pet_plan(chosen, existing, root, install):
    if not install:
        return [f"Uninstall  {display(pet.directory)}" for pet in chosen]
    plan = []
    for pet in chosen:
        previous = existing.get(pet.id)
        operation = "Replace" if previous else "Install"
        plan.append(f"{operation}  {display(root / pet.id)}")
        if previous and previous.directory != root / pet.id:
            plan.append(
                f"  Remove old directory: {display(previous.directory)}"
            )
    return plan
