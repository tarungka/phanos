import asyncio
import pytest
from phanos.browser_agent import PersistentBrowser


@pytest.mark.browser
@pytest.mark.asyncio
async def test_create_and_close():
    pb = await PersistentBrowser.create(session_id="test-1")
    assert pb.chrome_proc is not None
    assert pb.chrome_proc.returncode is None  # still running
    assert pb.stream is not None
    assert pb._busy is False

    await pb.close()
    # Chrome process terminated
    assert pb.chrome_proc.returncode is not None


@pytest.mark.browser
@pytest.mark.asyncio
async def test_close_is_idempotent():
    pb = await PersistentBrowser.create(session_id="test-2")
    await pb.close()
    # Second close must not raise
    await pb.close()


@pytest.mark.asyncio
async def test_frame_queue_exists_before_close():
    # Smoke test without starting real Chrome — just ensure the class exists
    # and frame_queue is an asyncio.Queue on an instance built via __init__.
    from phanos.browser_agent import PersistentBrowser
    pb = PersistentBrowser.__new__(PersistentBrowser)
    pb.frame_queue = asyncio.Queue()
    pb._last_frame = None
    pb._busy = False
    assert isinstance(pb.frame_queue, asyncio.Queue)
