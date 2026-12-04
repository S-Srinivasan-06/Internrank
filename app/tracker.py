"""Application tracker: statuses, the stale ("Ghosted?") check, and the .xlsx export.

SQLite (table `applications`) is the source of truth. The spreadsheet at TRACKER_PATH is rewritten after every change,
so edits belong in the app; the file is for reading, filtering and sharing.
"""
from __future__ import annotations

import os
import threading
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

STATUSES = ["Saved", "Applied", "OA/Assessment", "Interview", "Offer", "Rejected", "Ghosted", "Withdrawn"]
RESPONDED = ["OA/Assessment", "Interview", "Offer", "Rejected"]   # the employer answered in some way
STALE_DAYS = 21
IST = timezone(timedelta(hours=5, minutes=30))

# fills per status: soft tints from the app palette, readable with black text
FILLS = {"Saved": "EEEDF2", "Applied": "E4DEFB", "OA/Assessment": "DCEBFA", "Interview": "FCEFD2",
         "Offer": "D9F2DF", "Rejected": "F8DCDC", "Ghosted": "E2E2E6", "Withdrawn": "EFEFEF"}
COLUMNS = [  # header, key, width
    ("ID", "id", 6), ("Company", "company", 24), ("Role", "role", 34), ("Status", "status", 16),
    ("Applied on", "applied_on", 13), ("Next step", "next_step", 24), ("Next date", "next_date", 13),
    ("Contact channel", "contact_channel", 18), ("Notes", "notes", 40), ("URL", "url", 40),
    ("Updated", "updated_at", 17), ("Ghosted?", None, 11),
]


def _parse_ts(iso: str) -> datetime:
    d = datetime.fromisoformat(iso)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def is_stale(app: dict, now: datetime | None = None) -> bool:
    """Applied, and no update for more than STALE_DAYS days. Computed when read, so it is never out of date."""
    if app.get("status") != "Applied" or not app.get("updated_at"):
        return False
    now = now or datetime.now(timezone.utc)
    return now - _parse_ts(app["updated_at"]) > timedelta(days=STALE_DAYS)


def with_flags(app: dict, now: datetime | None = None) -> dict:
    return app | {"stale": is_stale(app, now)}


_export_lock = threading.Lock()   # API handlers run in a thread pool: one export at a time


def export_xlsx(apps: list[dict], path: Path) -> dict:
    """Write the workbook to a temp file, then swap it in. The database already has the change, so an export
    problem (file open in Excel, disk error) is reported, never raised."""
    path = Path(path)
    with _export_lock:
        try:
            return _write(apps, path)
        except PermissionError:
            return {"ok": False, "error": "The tracker file is open in another program (Excel?). Close it; the next "
                                          "change, or Export, writes it again. Your change is saved in the app."}
        except OSError as e:
            return {"ok": False, "error": f"Could not write the tracker file ({e.strerror or type(e).__name__}). "
                                          "Your change is saved in the app."}
        finally:   # never leave a half-written temp file behind
            tmp = path.with_name(path.stem + ".tmp" + path.suffix)
            try:
                if tmp.is_file():
                    tmp.unlink()
            except OSError:
                pass


def _write(apps: list[dict], path: Path) -> dict:
    from openpyxl import Workbook
    from openpyxl.formatting.rule import FormulaRule
    from openpyxl.styles import Font, PatternFill, Alignment
    from openpyxl.worksheet.datavalidation import DataValidation

    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    head_font, head_fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="22212A")
    for col, (header, _, width) in enumerate(COLUMNS, start=1):
        c = ws.cell(row=1, column=col, value=header)
        c.font, c.fill = head_font, head_fill
        ws.column_dimensions[c.column_letter].width = width
    for r, a in enumerate(apps, start=2):
        for col, (_, key, _) in enumerate(COLUMNS, start=1):
            if key is None:
                continue
            v = a.get(key)
            if key in ("applied_on", "next_date") and v:
                v = date.fromisoformat(v)
            elif key == "updated_at" and v:
                v = _parse_ts(v).astimezone(IST).replace(tzinfo=None)
            cell = ws.cell(row=r, column=col, value=v)
            if key in ("applied_on", "next_date"):
                cell.number_format = "dd mmm yyyy"
            elif key == "updated_at":
                cell.number_format = "dd mmm yyyy hh:mm"
            elif key == "notes":
                cell.alignment = Alignment(wrap_text=True, vertical="top")
        # recomputed by Excel every time the file is opened, so it stays current while the file sits there
        ws.cell(row=r, column=12, value=f'=IF(AND($D{r}="Applied",TODAY()-INT($K{r})>{STALE_DAYS}),"Ghosted?","")')

    last = max(len(apps) + 1, 2)
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:L{last}"
    dv = DataValidation(type="list", formula1='"' + ",".join(STATUSES) + '"', allow_blank=False,
                        showErrorMessage=True, errorTitle="Status", error="Pick a status from the list.")
    ws.add_data_validation(dv)
    dv.add(f"D2:D{last}")
    for s, color in FILLS.items():
        ws.conditional_formatting.add(f"A2:K{last}", FormulaRule(formula=[f'$D2="{s}"'],
                                                                  fill=PatternFill("solid", bgColor=color)))
    ws.conditional_formatting.add(f"L2:L{last}", FormulaRule(formula=['$L2="Ghosted?"'],
                                                              font=Font(bold=True, color="B42318")))

    sm = wb.create_sheet("Summary")
    sm["A1"], sm["B1"] = "Status", "Count"
    sm["A1"].font = sm["B1"].font = Font(bold=True)
    for i, s in enumerate(STATUSES, start=2):   # data rows only, never the header
        sm.cell(row=i, column=1, value=s)
        sm.cell(row=i, column=2, value=f"=COUNTIF(Applications!$D$2:$D${last},A{i})")
    n = len(STATUSES) + 1          # last status row
    rows = {"Total": f"=SUM(B2:B{n})",
            "Sent (all but Saved)": f"=B{n + 2}-B2",
            "Responded (" + ", ".join(RESPONDED) + ")": "=" + "+".join(
                f"B{STATUSES.index(s) + 2}" for s in RESPONDED),
            "Response rate": f'=IF(B{n + 3}=0,"",B{n + 4}/B{n + 3})',
            # "~?" is a literal "?" (a bare ? is a COUNTIF wildcard); rows from 2 so the header isn't counted
            "Ghosted? (Applied, no update for over 21 days)": f'=COUNTIF(Applications!$L$2:$L${last},"Ghosted~?")'}
    for i, (label, formula) in enumerate(rows.items(), start=n + 2):
        sm.cell(row=i, column=1, value=label).font = Font(bold=True)
        sm.cell(row=i, column=2, value=formula)
    sm.cell(row=n + 5, column=2).number_format = "0%"
    sm.cell(row=n + 8, column=1, value="Rewritten by InternRank after every change. Edit applications in the app.")
    sm.column_dimensions["A"].width = 46
    sm.column_dimensions["B"].width = 10

    tmp = path.with_name(path.stem + ".tmp" + path.suffix)
    wb.save(tmp)
    os.replace(tmp, path)   # PermissionError here = the target is open in Excel (Windows locks it)
    return {"ok": True, "path": str(path), "rows": len(apps)}
