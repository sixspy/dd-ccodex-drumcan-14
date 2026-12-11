"""正式册的整笔写入：册页、册脊、占用和序号游标同一事务。

甲路径越阈闸门也在这里：负载越阈的通道，闸门判定与落库在同一个
IMMEDIATE 事务里完成，并发洪峰在写锁前串行，不会两边都写成正式净增。
"""

from __future__ import annotations

import json
import time

from drumcan.services.clock_svc import peek_next
from drumcan.services.load_svc import channel_load
from drumcan.services.reject_svc import write_reject


def wall_now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def verify_pair(conn, folio_id: int) -> bool:
    folio = conn.execute(
        "SELECT id, crc_hex, nom_bits, dat_bits FROM log_folio WHERE id = ?",
        (folio_id,),
    ).fetchone()
    stub = conn.execute(
        "SELECT folio_id, crc_hex, nom_bits, dat_bits FROM folio_stub WHERE folio_id = ?",
        (folio_id,),
    ).fetchone()
    if folio is None or stub is None:
        return False
    return (
        folio["crc_hex"] == stub["crc_hex"]
        and int(folio["nom_bits"]) == int(stub["nom_bits"])
        and int(folio["dat_bits"]) == int(stub["dat_bits"])
    )


def _insert_folio_pair(conn, report: dict, operator_name: str, ms: int, wall: str) -> int:
    """册页、册脊、占用、序号游标的整笔插入。调用方必须已经持有事务。"""
    wire = report.get("wire") or {}
    cur = conn.execute(
        """
        INSERT INTO log_folio (
            channel, arbitration_id, extended, ecu_name, dlc, payload_hex, payload_len,
            brs, esi, remote, sequence, crc_hex, stuff_count, nom_bits, dat_bits,
            nominal_bitrate, data_bitrate, clean, fault_tags, received_ms, wall_text,
            retry_count, idempotency_key, operator_name
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
        """,
        (
            report["channel"],
            int(report["arbitration"]["value"]),
            1 if report["arbitration"]["extended"] else 0,
            report["ecu_name"],
            int(report["dlc"]["code"]),
            report["payload_hex"],
            int(report["dlc"]["actual_len"]),
            int(report["brs"]["control"]),
            int(report["esi"]["bit"]),
            1 if report["remote"]["remote"] else 0,
            int(report["sequence"]["value"]),
            wire.get("crc_hex") or "",
            int(wire.get("stuff_count") or 0),
            int(wire.get("nom_bits") or 0),
            int(wire.get("dat_bits") or 0),
            int(report["nominal_bitrate"]),
            int(report["data_bitrate"]),
            1 if report.get("clean") else 0,
            json.dumps(report.get("fault_tags") or [], ensure_ascii=False),
            ms,
            wall,
            report["idempotency_key"],
            operator_name,
        ),
    )
    folio_id = int(cur.lastrowid)
    conn.execute(
        """
        INSERT INTO folio_stub (folio_id, crc_hex, nom_bits, dat_bits, written_ms)
        VALUES (?, ?, ?, ?, ?)
        """,
        (
            folio_id,
            wire.get("crc_hex") or "",
            int(wire.get("nom_bits") or 0),
            int(wire.get("dat_bits") or 0),
            ms,
        ),
    )
    conn.execute(
        """
        INSERT INTO occupancy (
            channel, nom_bits, dat_bits, nominal_bitrate, data_bitrate, at_ms, source
        ) VALUES (?, ?, ?, ?, ?, ?, 'folio')
        """,
        (
            report["channel"],
            int(wire.get("nom_bits") or 0),
            int(wire.get("dat_bits") or 0),
            int(report["nominal_bitrate"]),
            int(report["data_bitrate"]),
            ms,
        ),
    )
    conn.execute(
        """
        INSERT INTO seq_cursor (channel, last_sequence, last_ms)
        VALUES (?, ?, ?)
        ON CONFLICT(channel) DO UPDATE SET
            last_sequence = excluded.last_sequence,
            last_ms = excluded.last_ms
        """,
        (report["channel"], int(report["sequence"]["value"]), ms),
    )
    return folio_id


def commit_folio(conn, report: dict, operator_name: str) -> int:
    ms = peek_next(conn)
    wall = wall_now()
    conn.execute("BEGIN")
    try:
        folio_id = _insert_folio_pair(conn, report, operator_name, ms, wall)
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    if not verify_pair(conn, folio_id):
        quarantine(conn, folio_id, operator_name)
        raise RuntimeError("册页与册脊没有成对落库")
    return folio_id


def commit_folio_gated(conn, report: dict, operator_name: str) -> dict:
    """甲路径闸门：负载越阈的通道拒写正式册，只留拒写痕迹。

    闸门判定（读占用窗口）与落库（册页或拒写痕迹）在同一个 IMMEDIATE
    事务里。并发洪峰在 SQLite 写锁前串行，后到的事务看到的是已更新的
    占用，不会两边都写成正式净增。
    """
    channel_name = report["channel"]
    conn.execute("BEGIN IMMEDIATE")
    try:
        load = channel_load(conn, channel_name)
        if load is not None and float(load["load_pct"]) > float(load["threshold_pct"]):
            ms = peek_next(conn)
            reject_id = write_reject(conn, report, operator_name, load, ms, wall_now())
            conn.execute("COMMIT")
            return {
                "accepted": False,
                "reject_id": reject_id,
                "load": {
                    "channel": load["channel"],
                    "load_pct": load["load_pct"],
                    "threshold_pct": load["threshold_pct"],
                    "tone": load["tone"],
                    "lamp": load["lamp"],
                },
            }
        ms = peek_next(conn)
        folio_id = _insert_folio_pair(conn, report, operator_name, ms, wall_now())
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    if not verify_pair(conn, folio_id):
        quarantine(conn, folio_id, operator_name)
        raise RuntimeError("册页与册脊没有成对落库")
    return {"accepted": True, "folio_id": folio_id, "load": None}


def quarantine(conn, folio_id: int, operator_name: str) -> None:
    """册脊缺失时撤回册页，避免半写留在正式册。"""
    row = conn.execute("SELECT * FROM log_folio WHERE id = ?", (folio_id,)).fetchone()
    conn.execute("BEGIN")
    try:
        if row is not None:
            conn.execute(
                """
                INSERT INTO scrap_bin (
                    channel, arbitration_id, extended, dlc, payload_hex, sequence,
                    reasons, summary, received_ms, wall_text, operator_name,
                    nom_bits, dat_bits, nominal_bitrate, data_bitrate
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row["channel"],
                    row["arbitration_id"],
                    row["extended"],
                    row["dlc"],
                    row["payload_hex"],
                    row["sequence"],
                    json.dumps([{"code": "pair_broken", "text": "录包册页与册脊没有成对落库"}], ensure_ascii=False),
                    "录包册页与册脊没有成对落库",
                    row["received_ms"],
                    row["wall_text"],
                    operator_name,
                    row["nom_bits"],
                    row["dat_bits"],
                    row["nominal_bitrate"],
                    row["data_bitrate"],
                ),
            )
            conn.execute("DELETE FROM folio_stub WHERE folio_id = ?", (folio_id,))
            conn.execute("DELETE FROM log_folio WHERE id = ?", (folio_id,))
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def bump_retry(conn, folio_id: int) -> dict:
    row = conn.execute(
        "SELECT id, retry_count, payload_hex, received_ms, wall_text FROM log_folio WHERE id = ?",
        (folio_id,),
    ).fetchone()
    if row is None:
        raise RuntimeError("重传找不到原册页")
    conn.execute(
        "UPDATE log_folio SET retry_count = retry_count + 1 WHERE id = ?",
        (folio_id,),
    )
    return {
        "folio_id": int(row["id"]),
        "retry_count": int(row["retry_count"]) + 1,
        "payload_hex": row["payload_hex"],
        "received_ms": int(row["received_ms"]),
        "wall_text": row["wall_text"],
    }
