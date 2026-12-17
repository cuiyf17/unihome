"""Audit regression tests for S10b XiaoAiBridge fix (R1[61])."""
from __future__ import annotations

import asyncio

from unihome.voice.mina import MinaDevice
from unihome.voice.xiaoai_bridge import BridgeSettings, XiaoAiBridge


class _FakeMina:
    async def device_list(self) -> list[MinaDevice]:
        return [MinaDevice(device_id="m1", hardware="LX06", miot_did="3001", name="Speaker")]

    async def conversations(self, _dev: MinaDevice, *, limit: int = 5) -> list:
        return []

    async def pause(self, _dev: MinaDevice) -> bool:
        return True

    async def tts(self, _dev: MinaDevice, _text: str) -> bool:
        return True


async def test_configure_disabled_cancels_inflight_speaker_tasks() -> None:
    ask_started = asyncio.Event()
    ask_cancelled = asyncio.Event()
    spoke: list[str] = []

    async def slow_ask(_cmd: str, _did: str) -> str:
        ask_started.set()
        try:
            await asyncio.sleep(10)
            return "late answer"
        except asyncio.CancelledError:
            ask_cancelled.set()
            raise

    async def fake_speak(did: str, _dev: MinaDevice, text: str) -> None:
        spoke.append(f"{did}:{text}")

    bridge = XiaoAiBridge(_FakeMina(), ask=slow_ask, speak=fake_speak)  # type: ignore[arg-type]
    bridge.configure(BridgeSettings(enabled=True, speakers=["3001"], stop_xiaoai=False))
    dev = MinaDevice(device_id="m1", hardware="LX06", miot_did="3001", name="Speaker")
    sp = bridge._speakers["3001"]
    sp.task = asyncio.create_task(bridge._answer(sp, dev, "开灯"))

    await ask_started.wait()
    bridge.configure(BridgeSettings(enabled=False, speakers=["3001"], stop_xiaoai=False))
    await asyncio.sleep(0)
    await asyncio.sleep(0)

    assert ask_cancelled.is_set()
    assert sp.task is None
    assert spoke == []
    await bridge.async_stop()
