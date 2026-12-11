"""投喂与预览的入口。预览不落库，投喂才写册或写匣。

甲路径（drumcan-14 选定口径，不再改口）：负载越阈的通道，本该入正式册的
帧被闸门拒写，只留下拒写痕迹；预览同样预报这一结局，不另说一套。
"""

from __future__ import annotations

from drumcan.services.decode_svc import judge
from drumcan.services.guard_svc import bump_retry, commit_folio_gated
from drumcan.services.load_svc import channel_load, health_lamp, load_board
from drumcan.services.scrap_svc import write_scrap


def _slim(report: dict, keep_stream: bool) -> dict:
    data = dict(report)
    wire = dict(data.get("wire") or {}) if data.get("wire") else None
    if wire is not None and not keep_stream:
        wire.pop("dynamic_stuffed", None)
        wire.pop("fields", None)
    data["wire"] = wire
    if not keep_stream:
        data.pop("cut_watch", None)
    return data


def _load_brief(load: dict) -> dict:
    return {
        "channel": load["channel"],
        "load_pct": load["load_pct"],
        "threshold_pct": load["threshold_pct"],
        "tone": load["tone"],
        "lamp": load["lamp"],
    }


def _overload(conn, channel_name: str) -> dict | None:
    """通道当前越阈则返回负载行，否则 None。预览与投喂共用同一口径。"""
    load = channel_load(conn, channel_name)
    if load is not None and float(load["load_pct"]) > float(load["threshold_pct"]):
        return load
    return None


def ingest(conn, body: dict, operator_name: str, persist: bool) -> dict:
    report = judge(conn, body)
    if not persist:
        would = report["disposition"]
        load = None
        if would == "folio":
            load = _overload(conn, report["channel"])
            if load is not None:
                would = "overload_reject"
        return {
            "ok": True,
            "disposition": "preview",
            "would": would,
            "persisted": False,
            "folio_id": None,
            "scrap_id": None,
            "reject_id": None,
            "load": _load_brief(load) if load else None,
            "report": _slim(report, True),
        }
    if report["disposition"] == "retry":
        bumped = bump_retry(conn, int(report["retry_folio_id"]))
        return {
            "ok": True,
            "disposition": "retry",
            "would": "retry",
            "persisted": True,
            "folio_id": bumped["folio_id"],
            "scrap_id": None,
            "reject_id": None,
            "retry_count": bumped["retry_count"],
            "received_ms": bumped["received_ms"],
            "report": _slim(report, False),
        }
    if report["disposition"] != "folio":
        scrap_id = write_scrap(conn, report, operator_name)
        return {
            "ok": True,
            "disposition": "scrap",
            "would": "scrap",
            "persisted": True,
            "folio_id": None,
            "scrap_id": scrap_id,
            "reject_id": None,
            "report": _slim(report, False),
        }
    outcome = commit_folio_gated(conn, report, operator_name)
    if not outcome["accepted"]:
        board = load_board(conn)
        return {
            "ok": True,
            "disposition": "overload_reject",
            "would": "folio",
            "persisted": False,
            "folio_id": None,
            "scrap_id": None,
            "reject_id": outcome["reject_id"],
            "load": outcome["load"],
            "health": health_lamp(board["channels"]),
            "report": _slim(report, False),
        }
    return {
        "ok": True,
        "disposition": "folio",
        "would": "folio",
        "persisted": True,
        "folio_id": outcome["folio_id"],
        "scrap_id": None,
        "reject_id": None,
        "report": _slim(report, False),
    }
