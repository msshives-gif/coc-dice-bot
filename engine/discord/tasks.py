"""Keep interaction tasks alive until they finish, including across awaits."""
import asyncio


pending = set()


def schedule(handler):
    task = asyncio.create_task(handler)
    pending.add(task)
    task.add_done_callback(pending.discard)
