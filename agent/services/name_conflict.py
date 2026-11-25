"""Unique names: turn the database's refusal into a sentence the UI can show."""

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session


class DuplicateNameError(Exception):
    """Another row of the same kind already has this name. The message is for people."""


def commit_unique_name(session: Session, kind: str, name: str) -> None:
    """Commit, or roll back and raise DuplicateNameError when the name is taken.

    The database decides, so two requests racing for one name cannot both win, and MySQL's
    case-insensitive comparison of these names ('Prod' and 'prod' are one name there) is
    reported the same way.
    """
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateNameError(
            f"{kind} named {name!r} already exists. Choose another name."
        ) from exc
