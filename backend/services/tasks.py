from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.exc import StaleDataError

from backend.models import Task
from backend.repositories.tasks import owned_task
from backend.schemas import TaskCreate, TaskUpdate


async def create(db: AsyncSession, user_id: int, value: TaskCreate) -> Task:
    if value.client_id:
        existing: Task | None = await db.scalar(
            select(Task).where(Task.user_id == user_id, Task.client_id == value.client_id)
        )
        if existing is not None:
            return existing
    fields = value.model_dump(exclude={"task_title", "task_description"})
    task = Task(
        user_id=user_id, title=value.task_title, description=value.task_description, **fields
    )
    db.add(task)
    try:
        await db.commit()
    except IntegrityError:
        await db.rollback()
        if value.client_id:
            existing = await db.scalar(
                select(Task).where(Task.user_id == user_id, Task.client_id == value.client_id)
            )
            if existing is not None:
                return existing
        raise
    await db.refresh(task)
    return task


def check_version(task: Task, expected: int | None) -> None:
    if expected is not None and task.version != expected:
        raise HTTPException(409, "Task changed on another device. Refresh before editing.")


async def commit(db: AsyncSession) -> None:
    try:
        await db.commit()
    except StaleDataError:
        await db.rollback()
        raise HTTPException(
            409, "Task changed on another device. Refresh before editing."
        ) from None


async def update(db: AsyncSession, task: Task, value: TaskUpdate) -> Task:
    check_version(task, value.expected_version)
    for key, field in value.model_dump(exclude_unset=True, exclude={"expected_version"}).items():
        if field is None and key in {"title", "is_completed", "priority", "tags"}:
            continue
        setattr(task, key, field)
    await commit(db)
    await db.refresh(task)
    return task


async def bulk(db: AsyncSession, user_id: int, ids: list[int], *, delete: bool) -> int:
    # Resolve the entire batch before mutating, so ownership errors cannot partially apply it.
    tasks = [await owned_task(db, task_id, user_id) for task_id in set(ids)]
    for task in tasks:
        if delete:
            task.deleted_at = datetime.now(timezone.utc)
        else:
            task.is_completed = True
    await commit(db)
    return len(tasks)
