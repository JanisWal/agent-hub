"""Shortcuts the tests share, built on what the program itself uses."""
from app import board, db, files


def suggest(user_id, project_id, kind, title, details=""):
    """A role found something: on the board the way agents.py puts it there (a bug at once, else a suggestion)."""
    with db.connect() as conn:
        item_id = board.add_from_ai(conn, project_id, kind, title, details, approved=kind == "bug", source="agent")
    return next(item for item in board.list_items(user_id, project_id) if item.id == item_id)


def upload_part(user_id, file_id, offset, data):
    """One run of an upload as the route writes it; returns how many blocks are in."""
    run = files.Run(user_id, file_id, offset, len(data))
    try:
        run.write(data)
    finally:
        received = run.close()
    return received
