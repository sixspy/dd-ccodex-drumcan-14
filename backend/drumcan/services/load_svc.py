"""总线负载板。灯色由占用时间相对门槛决定，越阈不会改报平稳。

甲路径（drumcan-14 选定口径，不再改口）：任一通道越阈，健康灯立刻熄灭；
越阈通道的投喂被闸门拒写，拒写痕迹落 reject_ledger。
"""

from __future__ import annotations

from drumcan.canfd.cuts import watch
from drumcan.canfd.loadmath import board_row
from drumcan.canfd.timing import inspect_channel
from drumcan.config import load_window_ms
from drumcan.services.registry_svc import get_channel, list_channels


def _window_rows(conn, channel: str, window_ms: int) -> list[dict]:
    edge = conn.execute(
        "SELECT COALESCE(MAX(at_ms), 0) AS m FROM occupancy WHERE channel = ?",
        (channel,),
    ).fetchone()
    right = int(edge["m"])
    left = right - window_ms
    rows = conn.execute(
        """
        SELECT channel, nom_bits, dat_bits, nominal_bitrate, data_bitrate, at_ms, source
        FROM occupancy
        WHERE channel = ? AND at_ms > ? AND at_ms <= ?
        """,
        (channel, left, right),
    ).fetchall()
    return [{key: row[key] for key in row.keys()} for row in rows]


def channel_load(conn, channel_name: str, window_ms: int | None = None) -> dict | None:
    """单通道当前窗口的负载行。闸门与页面共用同一口径，不许另算。"""
    channel = get_channel(conn, channel_name)
    if channel is None:
        return None
    span = window_ms if window_ms and window_ms > 0 else load_window_ms()
    rows = _window_rows(conn, channel_name, span)
    return board_row(channel, rows, span)


def health_lamp(channels: list[dict]) -> dict:
    """健康灯：任一通道越阈立刻熄灭，临阈不灭。灯色只认 tone，不自己重算。"""
    alarmed = [item["channel"] for item in channels if item.get("tone") == "alarm"]
    return {
        "on": not alarmed,
        "state": "alarm" if alarmed else "ok",
        "text": "熄灭" if alarmed else "健康",
        "alarm_channels": alarmed,
    }


def load_board(conn, window_ms: int | None = None) -> dict:
    span = window_ms if window_ms and window_ms > 0 else load_window_ms()
    channels = []
    for channel in list_channels(conn):
        rows = _window_rows(conn, channel["name"], span)
        item = board_row(channel, rows, span)
        timing = inspect_channel(channel, int(channel["nominal_bitrate"]), int(channel["data_bitrate"]))
        item["sample_nominal"] = timing["nominal"]["sample_point"]
        item["sample_data"] = timing["data"]["sample_point"]
        item["frame_count"] = len(rows)
        channels.append(item)
    hot = max(channels, key=lambda item: item["load_pct"]) if channels else None
    cut = watch(
        {
            "load_pct": hot["load_pct"] if hot else None,
            "threshold_pct": hot["threshold_pct"] if hot else None,
            "tone": hot["tone"] if hot else None,
        }
    )
    return {
        "ok": True,
        "window_ms": span,
        "channels": channels,
        "health": health_lamp(channels),
        "armed_cuts": cut["armed_cuts"],
        "cut_mutated": cut["cut_mutated"],
        "cut_watch": cut["notes"],
    }
