"""
Quarantine & Treatment Centre - TPM assessment prototype (Streamlit + SQLite)

Three portals (Nurse / Doctor / Admin). Prototype login: pick a portal, type any
username and any password. Every login is written to the database.
All data lives in one SQLite file and is shared by every user of the app.
The file is re-seeded with demo data automatically if it does not exist.
"""
import os
import random
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

# --------------------------------------------------------------------------- #
# Configuration (rules taken from the assumptions section of the submission)
# --------------------------------------------------------------------------- #
DB_PATH = Path(os.environ.get("QDB_PATH", Path(__file__).with_name("quarantine_demo.db")))
TOTAL_ROOMS = 74
FEVER_F = 100.4            # fever threshold (deg F) = 38 deg C
CURE_DAYS = 3              # consecutive fever-free days needed (Day 0 not counted)
BENCHMARK = 0.15           # expected mortality rate
PLAUSIBLE = (90.0, 109.0)  # outside this range -> "please confirm" warning
STRICT_ROLE_PER_USERNAME = True   # a username belongs to the portal it first logged into
SEED_HISTORY = True        # seed a few past outcomes so the mortality dashboard has data
ACTIVE = ("active", "ready_discharge", "death_pending")

STATES = {
    "needs_temp":        ("Needs temperature", "#e74c3c", "#ffffff", "🌡"),
    "ready_doctor":      ("Ready for doctor",  "#f5a623", "#1a1a1a", "🩺"),
    "visited":           ("Visited",           "#2ecc71", "#0b2e1a", "✔"),
    "pending_discharge": ("Pending discharge", "#3498db", "#ffffff", "➜"),
    "pending_removal":   ("Pending removal",   "#4a4a4a", "#ffffff", "✖"),
    "vacant":            ("Vacant",            "#e3e3e3", "#333333", "＋"),
}

# --------------------------------------------------------------------------- #
# Database helpers
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS users(
    username TEXT PRIMARY KEY, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1,
    first_seen TEXT, last_login TEXT, login_count INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS login_log(
    id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT, role TEXT, logged_in_at TEXT);
CREATE TABLE IF NOT EXISTS patients(
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, room_no INTEGER,
    admit_date TEXT NOT NULL, status TEXT NOT NULL, outcome TEXT,
    admitted_by TEXT, marked_by TEXT, marked_at TEXT, confirmed_by TEXT, confirmed_at TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS one_patient_per_room ON patients(room_no)
    WHERE status IN ('active','ready_discharge','death_pending');
CREATE TABLE IF NOT EXISTS temperatures(
    id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, day TEXT NOT NULL,
    temp_f REAL NOT NULL, fever_flag INTEGER NOT NULL, recorded_by TEXT, recorded_at TEXT,
    corrected INTEGER NOT NULL DEFAULT 0, original_temp_f REAL, corrected_by TEXT,
    corrected_at TEXT, UNIQUE(patient_id, day));
CREATE TABLE IF NOT EXISTS visits(
    id INTEGER PRIMARY KEY AUTOINCREMENT, patient_id INTEGER NOT NULL, day TEXT NOT NULL,
    doctor TEXT, fever_confirmed INTEGER NOT NULL, treatment TEXT, remarks TEXT,
    recorded_at TEXT, UNIQUE(patient_id, day));
"""


@contextmanager
def db(write=False):
    c = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL")
    except sqlite3.DatabaseError:
        pass
    c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    try:
        yield c
        c.execute("COMMIT")
    except BaseException:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        c.close()


def now_s():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def f_to_c(f):
    return (f - 32) * 5 / 9


def c_to_f(c):
    return c * 9 / 5 + 32


def fmt_temp(f):
    return f"{f:.1f} °F ({f_to_c(f):.1f} °C)"


# --------------------------------------------------------------------------- #
# Seeding (demo data: 74 rooms full, mixed states and streaks)
# --------------------------------------------------------------------------- #
FIRST = ["Aarav", "Vihaan", "Aditya", "Arjun", "Sai", "Reyansh", "Krishna", "Ishaan", "Rohan", "Kabir",
         "Ananya", "Diya", "Isha", "Meera", "Priya", "Riya", "Saanvi", "Sneha", "Tara", "Zoya",
         "Farhan", "Imran", "Sana", "Nikhil", "Pooja", "Rahul", "Neha", "Karan", "Divya", "Manish",
         "Aisha", "Varun", "Kavya", "Suresh", "Anjali", "Deepak", "Lata", "Mohan", "Rekha", "Yash"]
LAST = ["Sharma", "Patil", "Desai", "Mehta", "Khan", "Iyer", "Nair", "Gupta", "Joshi", "Kulkarni",
        "Shah", "Verma", "Reddy", "Singh", "Pawar", "Naik", "Chavan", "Shetty", "Rao", "Bhatt",
        "Fernandes", "D'Souza", "Qureshi", "Menon", "Jain", "Kapoor", "Malhotra", "Sawant", "More", "Gokhale"]
TREATMENTS = ["Paracetamol + fluids", "IV fluids, monitor", "Antiviral course day 2", "Antiviral course day 3",
              "Rest, oral hydration", "Paracetamol, continue observation", "Oxygen support, monitor SpO2"]


def seed_db(c):
    rnd = random.Random(7)
    base = date.today()
    c.execute("DELETE FROM settings")
    c.execute("INSERT INTO settings VALUES('seed_date', ?)", (base.isoformat(),))
    c.execute("INSERT INTO settings VALUES('offset_days', '0')")

    names = [f"{f} {l}" for f in FIRST for l in LAST]
    rnd.shuffle(names)
    rooms = list(range(1, TOTAL_ROOMS + 1))
    rnd.shuffle(rooms)

    def fever_t():
        return round(rnd.uniform(100.6, 103.8), 1)

    def normal_t():
        return round(rnd.uniform(97.4, 99.4), 1)

    def rand_af(lo_a=1):
        a = rnd.randint(lo_a, 9)
        return a, rnd.randint(max(0, a - 4), a - 1)

    specs = []
    for a in (3, 4, 5, 3):                       # amber, today's normal reading completes a 3-day streak
        specs.append(("ready_doctor", a, a - 3, False))
    for _ in range(14):                          # other amber
        a = rnd.randint(0, 8)
        if a == 0:
            specs.append(("ready_doctor", 0, 0, True))
        else:
            specs.append(("ready_doctor", a, rnd.randint(max(0, a - 4), a - 1), rnd.random() < 0.35))
    for a, f in [(4, 0), (5, 1), (6, 2), (5, 0), (7, 3), (4, 0)]:   # green, already eligible for discharge
        specs.append(("visited", a, f, False))
    for _ in range(19):                          # other green
        a = rnd.randint(0, 8)
        if a == 0:
            specs.append(("visited", 0, 0, True))
        else:
            specs.append(("visited", a, rnd.randint(max(0, a - 4), a - 1), rnd.random() < 0.25))
    for _ in range(24):                          # red, no reading yet today
        a, f = rand_af()
        specs.append(("needs_temp", a, f, False))
    for a, f in [(4, 0), (5, 1), (6, 0), (7, 2), (5, 0)]:           # blue
        specs.append(("pending_discharge", a, f, False))
    for a, f in [(2, 0), (6, 1)]:                # dark grey
        specs.append(("pending_removal", a, f, False))
    assert len(specs) == TOTAL_ROOMS

    for i, (state, a, f, today_fever) in enumerate(specs):
        admit = base - timedelta(days=a)
        status = {"pending_discharge": "ready_discharge", "pending_removal": "death_pending"}.get(state, "active")
        outcome = {"ready_discharge": "discharge", "death_pending": "death"}.get(status)
        cur = c.execute(
            "INSERT INTO patients(name, room_no, admit_date, status, outcome, admitted_by, marked_by, marked_at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            (names[i], rooms[i], admit.isoformat(), status, outcome, "nurse1",
             "doctor1" if outcome else None, now_s() if outcome else None))
        pid = cur.lastrowid
        for d in range(a):                        # past days: reading + doctor visit every day
            day = (admit + timedelta(days=d)).isoformat()
            fever = d <= f
            t = fever_t() if fever else normal_t()
            ts = f"{day} 08:30:00"
            c.execute("INSERT INTO temperatures(patient_id, day, temp_f, fever_flag, recorded_by, recorded_at)"
                      " VALUES(?,?,?,?,?,?)", (pid, day, t, int(t >= FEVER_F), "nurse1", ts))
            c.execute("INSERT INTO visits(patient_id, day, doctor, fever_confirmed, treatment, remarks, recorded_at)"
                      " VALUES(?,?,?,?,?,?,?)",
                      (pid, day, "doctor1", int(t >= FEVER_F), rnd.choice(TREATMENTS), "", f"{day} 12:00:00"))
        if state in ("ready_doctor", "visited", "pending_discharge"):   # today's reading
            fever = True if a == 0 else today_fever
            t = fever_t() if fever else normal_t()
            c.execute("INSERT INTO temperatures(patient_id, day, temp_f, fever_flag, recorded_by, recorded_at)"
                      " VALUES(?,?,?,?,?,?)", (pid, base.isoformat(), t, int(t >= FEVER_F), "nurse1", now_s()))
            if state in ("visited", "pending_discharge"):
                c.execute("INSERT INTO visits(patient_id, day, doctor, fever_confirmed, treatment, remarks, recorded_at)"
                          " VALUES(?,?,?,?,?,?,?)",
                          (pid, base.isoformat(), "doctor1", int(t >= FEVER_F), rnd.choice(TREATMENTS), "", now_s()))

    if SEED_HISTORY:                              # past confirmed outcomes: 20 discharged, 3 deceased
        for k in range(23):
            died = k in (4, 11, 18)
            adm = base - timedelta(days=rnd.randint(10, 25))
            c.execute("INSERT INTO patients(name, room_no, admit_date, status, outcome, admitted_by, marked_by,"
                      " marked_at, confirmed_by, confirmed_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (f"Past patient {k + 1}", None, adm.isoformat(), "deceased" if died else "discharged",
                       "death" if died else "discharge", "nurse1", "doctor1",
                       f"{adm} 10:00:00", "admin1", f"{adm} 16:00:00"))


def ensure_db():
    c0 = sqlite3.connect(DB_PATH, timeout=15)
    c0.executescript(SCHEMA)
    c0.commit()
    c0.close()
    with db(write=True) as c:
        seeded = c.execute("SELECT COUNT(*) FROM patients").fetchone()[0]
        if not seeded:
            seed_db(c)
        for u, r in (("nurse1", "nurse"), ("doctor1", "doctor"), ("admin1", "admin")):
            c.execute("INSERT OR IGNORE INTO users(username, role, first_seen, login_count) VALUES(?,?,?,0)",
                      (u, r, now_s()))


def reset_demo():
    with db(write=True) as c:
        for t in ("temperatures", "visits", "patients"):
            c.execute(f"DELETE FROM {t}")
        c.execute("DELETE FROM sqlite_sequence WHERE name IN ('temperatures','visits','patients')")
        seed_db(c)


# --------------------------------------------------------------------------- #
# Domain logic
# --------------------------------------------------------------------------- #
class Denied(Exception):
    pass


def require(role, *allowed):
    if role not in allowed:
        raise Denied(f"The {role} portal is not allowed to do this.")


def app_today(c):
    s = {r["key"]: r["value"] for r in c.execute("SELECT * FROM settings")}
    return date.fromisoformat(s["seed_date"]) + timedelta(days=int(s["offset_days"]))


def compute_streak(admit, today_d, temps, visits):
    """Consecutive fever-free days after Day 0. A missed reading breaks the streak.
    Today without a reading yet neither adds nor resets."""
    streak, d = 0, admit + timedelta(days=1)
    while d <= today_d:
        key = d.isoformat()
        t = temps.get(key)
        if t is None:
            if d != today_d:
                streak = 0
        else:
            fever = bool(visits[key]) if key in visits else bool(t["fever_flag"])
            streak = 0 if fever else streak + 1
        d += timedelta(days=1)
    return streak


def load_rooms(c):
    """Return (today, {room_no: info}) for all 74 rooms."""
    today_d = app_today(c)
    ts = today_d.isoformat()
    pats = c.execute(f"SELECT * FROM patients WHERE status IN ({','.join('?' * len(ACTIVE))})", ACTIVE).fetchall()
    temps, visits = {}, {}
    for r in c.execute("SELECT * FROM temperatures WHERE patient_id IN (SELECT id FROM patients WHERE status IN (?,?,?))", ACTIVE):
        temps.setdefault(r["patient_id"], {})[r["day"]] = r
    for r in c.execute("SELECT * FROM visits WHERE patient_id IN (SELECT id FROM patients WHERE status IN (?,?,?))", ACTIVE):
        visits.setdefault(r["patient_id"], {})[r["day"]] = r
    rooms = {n: {"room_no": n, "state": "vacant", "patient": None} for n in range(1, TOTAL_ROOMS + 1)}
    for p in pats:
        pt, pv = temps.get(p["id"], {}), visits.get(p["id"], {})
        admit = date.fromisoformat(p["admit_date"])
        streak = compute_streak(admit, today_d, pt, {k: v["fever_confirmed"] for k, v in pv.items()})
        today_temp, today_visit = pt.get(ts), pv.get(ts)
        if p["status"] == "ready_discharge":
            state = "pending_discharge"
        elif p["status"] == "death_pending":
            state = "pending_removal"
        elif today_temp is None:
            state = "needs_temp"
        elif today_visit is None:
            state = "ready_doctor"
        else:
            state = "visited"
        rooms[p["room_no"]] = {"room_no": p["room_no"], "state": state, "patient": dict(p), "streak": streak,
                               "day_no": (today_d - admit).days, "today_temp": today_temp,
                               "today_visit": today_visit,
                               "last_temp": max(pt.values(), key=lambda r: r["day"]) if pt else None}
    return today_d, rooms


def record_temperature(role, user, pid, temp_f, confirmed=False):
    require(role, "nurse")
    if temp_f is None or temp_f <= 0:
        return "error", "Enter a valid temperature."
    if not (PLAUSIBLE[0] <= temp_f <= PLAUSIBLE[1]) and not confirmed:
        return "error", (f"{fmt_temp(temp_f)} is outside the plausible range "
                         f"{PLAUSIBLE[0]:.0f}-{PLAUSIBLE[1]:.0f} °F. Tick the confirmation box to save it anyway.")
    with db(write=True) as c:
        today_d = app_today(c)
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            return "error", "This patient is locked (pending outcome or already closed). No more readings."
        try:
            c.execute("INSERT INTO temperatures(patient_id, day, temp_f, fever_flag, recorded_by, recorded_at)"
                      " VALUES(?,?,?,?,?,?)",
                      (pid, today_d.isoformat(), temp_f, int(temp_f >= FEVER_F), user, now_s()))
        except sqlite3.IntegrityError:
            first = c.execute("SELECT * FROM temperatures WHERE patient_id=? AND day=?",
                              (pid, today_d.isoformat())).fetchone()
            return "error", (f"Already recorded today: {fmt_temp(first['temp_f'])} by {first['recorded_by']} "
                             f"at {first['recorded_at'][11:16]}. Only one reading per patient per day.")
    return "success", f"Recorded {fmt_temp(temp_f)}."


def correct_temperature(role, user, pid, new_f, confirmed=False):
    require(role, "nurse")
    if new_f is None or new_f <= 0:
        return "error", "Enter a valid temperature."
    if not (PLAUSIBLE[0] <= new_f <= PLAUSIBLE[1]) and not confirmed:
        return "error", "Outside the plausible range. Tick the confirmation box to save it anyway."
    with db(write=True) as c:
        today_d = app_today(c)
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            return "error", "This patient is locked. Readings cannot be corrected."
        row = c.execute("SELECT * FROM temperatures WHERE patient_id=? AND day=?",
                        (pid, today_d.isoformat())).fetchone()
        if row is None:
            return "error", "There is no reading today to correct."
        if row["corrected"]:
            return "error", "This reading was already corrected once. It cannot be changed again."
        if p["admit_date"] == today_d.isoformat() and new_f < FEVER_F:
            return "error", f"The admission reading must still be {FEVER_F} °F or above."
        c.execute("UPDATE temperatures SET original_temp_f=temp_f, temp_f=?, fever_flag=?, corrected=1,"
                  " corrected_by=?, corrected_at=? WHERE id=?",
                  (new_f, int(new_f >= FEVER_F), user, now_s(), row["id"]))
    return "success", f"Corrected to {fmt_temp(new_f)} (original {fmt_temp(row['temp_f'])} kept in the log)."


def admit_patient(role, user, room_no, name, temp_f, confirmed=False):
    require(role, "nurse")
    name = (name or "").strip()
    if not name:
        return "error", "Enter the patient's name."
    if temp_f is None or temp_f <= 0:
        return "error", "Enter the first temperature."
    if temp_f < FEVER_F:
        return "error", f"Patients are admitted only with a fever ({FEVER_F} °F or above)."
    if temp_f > PLAUSIBLE[1] and not confirmed:
        return "error", "Outside the plausible range. Tick the confirmation box to save it anyway."
    with db(write=True) as c:
        today_d = app_today(c)
        try:
            cur = c.execute("INSERT INTO patients(name, room_no, admit_date, status, admitted_by)"
                            " VALUES(?,?,?, 'active', ?)", (name, room_no, today_d.isoformat(), user))
        except sqlite3.IntegrityError:
            return "error", f"Room {room_no} is not vacant. Admin has to confirm the previous outcome first."
        c.execute("INSERT INTO temperatures(patient_id, day, temp_f, fever_flag, recorded_by, recorded_at)"
                  " VALUES(?,?,?,?,?,?)", (cur.lastrowid, today_d.isoformat(), temp_f, 1, user, now_s()))
    return "success", f"{name} admitted to room {room_no} (Day 0, {fmt_temp(temp_f)})."


def save_visit(role, user, pid, fever_confirmed, treatment, remarks):
    require(role, "doctor")
    treatment = (treatment or "").strip()
    if fever_confirmed and not treatment:
        return "error", "Fever today: enter the treatment given or planned. Leave treatment blank only when there is no fever."
    with db(write=True) as c:
        today_d = app_today(c)
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            return "error", "This patient is locked."
        if c.execute("SELECT 1 FROM temperatures WHERE patient_id=? AND day=?",
                     (pid, today_d.isoformat())).fetchone() is None:
            return "error", "Today's temperature has not been recorded yet. The nurse has to record it first."
        try:
            c.execute("INSERT INTO visits(patient_id, day, doctor, fever_confirmed, treatment, remarks, recorded_at)"
                      " VALUES(?,?,?,?,?,?,?)",
                      (pid, today_d.isoformat(), user, int(fever_confirmed), treatment,
                       (remarks or "").strip(), now_s()))
        except sqlite3.IntegrityError:
            return "error", "A doctor visit is already saved for this patient today."
        temps = {r["day"]: r for r in c.execute("SELECT * FROM temperatures WHERE patient_id=?", (pid,))}
        visits = {r["day"]: r["fever_confirmed"] for r in c.execute("SELECT * FROM visits WHERE patient_id=?", (pid,))}
        streak = compute_streak(date.fromisoformat(p["admit_date"]), today_d, temps, visits)
        if streak >= CURE_DAYS:
            c.execute("UPDATE patients SET status='ready_discharge', outcome='discharge', marked_by=?, marked_at=?"
                      " WHERE id=?", (user, now_s(), pid))
            return "success", (f"Visit saved. {streak} fever-free days in a row — automatically marked ready "
                               "for discharge. Admin will confirm and free the room.")
    note = "" if treatment else " No treatment recorded (no fever)."
    return "success", f"Visit saved.{note}"


def assign_bed(role, user, room_no, name):
    """Admin places a name on a vacant bed. No temperature yet — nurse must record it."""
    require(role, "admin")
    name = (name or "").strip()
    if not name:
        return "error", "Enter the patient's name."
    with db(write=True) as c:
        today_d = app_today(c)
        try:
            c.execute("INSERT INTO patients(name, room_no, admit_date, status, admitted_by)"
                      " VALUES(?,?,?, 'active', ?)", (name, int(room_no), today_d.isoformat(), user))
        except sqlite3.IntegrityError:
            return "error", f"Room {room_no} is not vacant."
    return "success", (f"{name} assigned to room {room_no}. "
                       "The room now needs a temperature — the nurse records it.")


def promote_visited(actor):
    """Doctor already visited today and the fever-free streak is complete → discharge queue."""
    changed = False
    with db(write=True) as c:
        today_d = app_today(c)
        ts = today_d.isoformat()
        for p in c.execute("SELECT * FROM patients WHERE status='active'").fetchall():
            v = c.execute("SELECT doctor FROM visits WHERE patient_id=? AND day=?", (p["id"], ts)).fetchone()
            if v is None:
                continue
            temps = {r["day"]: r for r in c.execute("SELECT * FROM temperatures WHERE patient_id=?", (p["id"],))}
            visits = {r["day"]: r["fever_confirmed"] for r in c.execute(
                "SELECT * FROM visits WHERE patient_id=?", (p["id"],))}
            streak = compute_streak(date.fromisoformat(p["admit_date"]), today_d, temps, visits)
            if streak >= CURE_DAYS:
                c.execute("UPDATE patients SET status='ready_discharge', outcome='discharge', marked_by=?, marked_at=?"
                          " WHERE id=? AND status='active'",
                          (v["doctor"] or actor, now_s(), p["id"]))
                changed = True
    return changed


def mark_ready(role, user, pid):
    require(role, "doctor")
    with db(write=True) as c:
        today_d = app_today(c)
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            return "error", "This patient is locked."
        if c.execute("SELECT 1 FROM visits WHERE patient_id=? AND day=?", (pid, today_d.isoformat())).fetchone() is None:
            return "error", "Save today's visit first."
        temps = {r["day"]: r for r in c.execute("SELECT * FROM temperatures WHERE patient_id=?", (pid,))}
        visits = {r["day"]: r["fever_confirmed"] for r in c.execute("SELECT * FROM visits WHERE patient_id=?", (pid,))}
        streak = compute_streak(date.fromisoformat(p["admit_date"]), today_d, temps, visits)
        if streak < CURE_DAYS:
            return "error", f"Only {streak} of {CURE_DAYS} fever-free days. Discharge is not allowed yet."
        c.execute("UPDATE patients SET status='ready_discharge', outcome='discharge', marked_by=?, marked_at=?"
                  " WHERE id=?", (user, now_s(), pid))
    return "success", "Marked ready for discharge. Admin will confirm and free the room."


def mark_deceased(role, user, pid):
    require(role, "doctor")
    with db(write=True) as c:
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] != "active":
            return "error", "This patient is locked."
        c.execute("UPDATE patients SET status='death_pending', outcome='death', marked_by=?, marked_at=?"
                  " WHERE id=?", (user, now_s(), pid))
    return "success", "Death recorded. Admin will confirm and free the room."


def confirm_outcome(role, user, pid):
    require(role, "admin")
    with db(write=True) as c:
        p = c.execute("SELECT * FROM patients WHERE id=?", (pid,)).fetchone()
        if p is None or p["status"] not in ("ready_discharge", "death_pending"):
            return "error", "Nothing to confirm for this patient."
        new = "discharged" if p["status"] == "ready_discharge" else "deceased"
        c.execute("UPDATE patients SET status=?, confirmed_by=?, confirmed_at=? WHERE id=?",
                  (new, user, now_s(), pid))
    return "success", f"{p['name']} confirmed as {new}. Room {p['room_no']} is now vacant."


def mortality_stats():
    with db() as c:
        dis = c.execute("SELECT COUNT(*) FROM patients WHERE status='discharged'").fetchone()[0]
        dead = c.execute("SELECT COUNT(*) FROM patients WHERE status='deceased'").fetchone()[0]
        active = c.execute("SELECT COUNT(*) FROM patients WHERE status IN ('active')").fetchone()[0]
        pend = c.execute("SELECT COUNT(*) FROM patients WHERE status IN ('ready_discharge','death_pending')").fetchone()[0]
    total = dis + dead
    return {"discharged": dis, "deceased": dead, "total": total, "in_treatment": active, "pending": pend,
            "rate": (dead / total) if total else None}


# --------------------------------------------------------------------------- #
# UI helpers
# --------------------------------------------------------------------------- #
def flash(kind, msg):
    st.session_state.setdefault("flash", []).append((kind, msg))


def show_flash():
    for kind, msg in st.session_state.pop("flash", []):
        {"success": st.success, "error": st.error, "warning": st.warning}.get(kind, st.info)(msg)


def result(res):
    kind, msg = res
    flash(kind, msg)
    st.session_state.tbl_v = st.session_state.get("tbl_v", 0) + 1   # clears table row selections
    st.rerun()


def temp_inputs(key):
    """Unit + value + out-of-range confirmation. Returns (temp_f or None, confirmed)."""
    unit = st.radio("Unit", ["°F", "°C"], horizontal=True, key=f"unit_{key}")
    val = st.number_input("Temperature", value=None, step=0.1, format="%.1f",
                          placeholder="e.g. 101.2" if unit == "°F" else "e.g. 38.4", key=f"val_{key}")
    confirmed = st.checkbox(f"Confirm: this value is correct even if outside {PLAUSIBLE[0]:.0f}-{PLAUSIBLE[1]:.0f} °F",
                            key=f"conf_{key}")
    if val is None:
        return None, confirmed
    return (val if unit == "°F" else c_to_f(val)), confirmed


def state_chip(state):
    label, bg, fg, sym = STATES[state]
    return (f"<span style='background:{bg};color:{fg};padding:2px 10px;border-radius:12px;"
            f"font-size:0.85rem;font-weight:600'>{sym} {label}</span>")


def legend():
    st.markdown(" &nbsp; ".join(state_chip(s) for s in STATES), unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Patient panel
# --------------------------------------------------------------------------- #
def patient_panel(info, role, user):
    p = info["patient"]
    pid = p["id"]
    st.markdown(f"### Room {p['room_no']} · {p['name']}")
    st.markdown(state_chip(info["state"]), unsafe_allow_html=True)
    m1, m2, m3 = st.columns(3)
    m1.metric("Day", f"Day {info['day_no']}")
    m2.metric("Fever-free streak", f"{info['streak']} of {CURE_DAYS}")
    m3.metric("Today", fmt_temp(info["today_temp"]["temp_f"]) if info["today_temp"] else "Not measured")
    if info["today_temp"] is None and p["status"] == "active":
        st.caption("Today's reading is pending, so the streak shown is as of yesterday.")
    tt = info["today_temp"]

    # ---- Nurse actions
    if role == "nurse":
        st.markdown("#### Nurse actions")
        if p["status"] != "active":
            st.info("Locked: waiting for admin to confirm the outcome. No more readings.")
        elif tt is None:
            with st.form(f"temp_form_{pid}", clear_on_submit=True):
                f, conf = temp_inputs(f"rec_{pid}")
                if st.form_submit_button("Record today's temperature", type="primary"):
                    result(record_temperature(role, user, pid, f, conf))
        else:
            st.success(f"Today's reading: {fmt_temp(tt['temp_f'])} by {tt['recorded_by']} at {tt['recorded_at'][11:16]}"
                       + (" (corrected)" if tt["corrected"] else ""))
            if info["today_visit"]:
                st.caption("The doctor has already visited today.")
            if not tt["corrected"]:
                with st.expander("Correct this reading (allowed once)"):
                    with st.form(f"corr_form_{pid}", clear_on_submit=True):
                        f, conf = temp_inputs(f"cor_{pid}")
                        if st.form_submit_button("Save correction"):
                            result(correct_temperature(role, user, pid, f, conf))

    # ---- Doctor actions
    if role == "doctor":
        st.markdown("#### Doctor actions")
        if p["status"] == "ready_discharge":
            st.info(f"Marked ready for discharge by {p['marked_by']}. Waiting for admin to confirm.")
        elif p["status"] == "death_pending":
            st.info(f"Death recorded by {p['marked_by']}. Waiting for admin to confirm.")
        else:
            if tt is None:
                st.warning("Today's temperature has not been recorded yet. The nurse records it first, "
                           "then the patient appears in your 'Ready for doctor' list.")
            elif info["today_visit"] is None:
                sys_fever = bool(tt["fever_flag"])
                st.write(f"Today's temperature: **{fmt_temp(tt['temp_f'])}**. "
                         f"System flag: **{'Fever' if sys_fever else 'No fever'}** (threshold {FEVER_F} °F).")
                with st.form(f"visit_form_{pid}", clear_on_submit=True):
                    fever = st.radio("Fever today? (confirm or override the system flag)",
                                     ["Fever", "No fever"], index=0 if sys_fever else 1, horizontal=True)
                    treat = st.text_area("Treatment", placeholder="Required if fever. Leave blank if no fever.")
                    st.caption("No fever: treatment can be blank. Fever: treatment is required. "
                               "If this visit completes 3 fever-free days, the patient is sent to discharge automatically.")
                    rem = st.text_area("Remarks (optional)")
                    if st.form_submit_button("Save visit", type="primary"):
                        st.session_state.doc_focus = p["room_no"]
                        result(save_visit(role, user, pid, fever == "Fever", treat, rem))
            else:
                v = info["today_visit"]
                st.success(f"Visit saved by {v['doctor']}: {v['treatment']}"
                           + (f" · {v['remarks']}" if v["remarks"] else "")
                           + f" · Fever: {'yes' if v['fever_confirmed'] else 'no'}")
            can_ready = info["today_visit"] is not None and info["streak"] >= CURE_DAYS and p["status"] == "active"
            if info["streak"] >= CURE_DAYS and info["today_visit"] is None and p["status"] == "active":
                st.info(f"**{CURE_DAYS} fever-free days reached.** Save today's visit (no fever) and discharge is marked automatically.")
            if can_ready:
                st.warning("This visit already qualifies. Mark ready for discharge if it was not sent automatically.")
            if can_ready and st.button("Mark ready for discharge", key=f"ready_{pid}", type="primary"):
                result(mark_ready(role, user, pid))
            if p["status"] == "active" and not can_ready and not (info["streak"] >= CURE_DAYS and info["today_visit"] is None):
                st.caption(f"Discharge needs {CURE_DAYS} consecutive fever-free days "
                           f"(currently {info['streak']}) and today's visit. It is marked automatically when both are met.")
            with st.expander("Record death"):
                ok = st.checkbox("I confirm this patient has died. This cannot be undone.", key=f"dead_ok_{pid}")
                if st.button("Mark deceased", disabled=not ok, key=f"dead_{pid}"):
                    result(mark_deceased(role, user, pid))

    # ---- Admin actions
    if role == "admin":
        st.markdown("#### Admin actions")
        if p["status"] in ("ready_discharge", "death_pending"):
            what = "discharge" if p["status"] == "ready_discharge" else "death"
            st.write(f"Doctor {p['marked_by']} recorded a **{what}**. Confirm to free the room.")
            if st.button(f"Confirm {what} and free room", key=f"confirm_{pid}", type="primary"):
                result(confirm_outcome(role, user, pid))
        else:
            st.caption("Nothing waiting for admin on this patient. Admin cannot edit clinical data.")

    # ---- History (everyone)
    with db() as c:
        temps = pd.read_sql_query("SELECT day, temp_f, fever_flag, recorded_by, corrected, original_temp_f "
                                  "FROM temperatures WHERE patient_id=? ORDER BY day", c, params=(pid,))
        visits = pd.read_sql_query("SELECT day, doctor, fever_confirmed, treatment, remarks FROM visits "
                                   "WHERE patient_id=? ORDER BY day", c, params=(pid,))
    st.markdown("#### Temperature history")
    if len(temps):
        lo = float(temps["temp_f"].min())
        hi = float(temps["temp_f"].max())
        pad = max(0.4, (hi - lo) * 0.15) if hi > lo else 0.8
        y_min, y_max = lo - pad, hi + pad
        show_threshold = y_min <= FEVER_F <= y_max
        plot_df = temps[["day", "temp_f"]].copy()
        plot_df["day"] = pd.to_datetime(plot_df["day"])
        try:
            import altair as alt
            base = alt.Chart(plot_df).mark_line(point=True).encode(
                x=alt.X("day:T", title="Date"),
                y=alt.Y("temp_f:Q", title="Temperature (°F)", scale=alt.Scale(domain=[y_min, y_max])),
                tooltip=["day:T", "temp_f:Q"],
            ).properties(height=220)
            if show_threshold:
                rule = alt.Chart(pd.DataFrame({"y": [FEVER_F]})).mark_rule(
                    color="#e74c3c", strokeDash=[4, 4]).encode(y="y:Q")
                st.altair_chart(base + rule, use_container_width=True)
            else:
                st.altair_chart(base, use_container_width=True)
                st.caption(f"Fever threshold {FEVER_F} °F is outside this zoom ({y_min:.1f}–{y_max:.1f} °F).")
        except Exception:
            st.line_chart(plot_df.set_index("day")[["temp_f"]].rename(
                columns={"temp_f": "Temperature (°F)"}), height=220)
            st.caption(f"Fever threshold: {FEVER_F} °F")
        t = temps.copy()
        t["Fever flag"] = t["fever_flag"].map({1: "Fever", 0: "No fever"})
        t["Corrected"] = t.apply(
            lambda r: f"yes (was {r['original_temp_f']:.1f})" if r["corrected"] else "", axis=1)
        st.dataframe(t[["day", "temp_f", "Fever flag", "recorded_by", "Corrected"]].rename(
            columns={"day": "Date", "temp_f": "°F", "recorded_by": "Recorded by"}),
            hide_index=True, use_container_width=True)
    st.markdown("#### Doctor visits")
    if len(visits):
        v = visits.copy()
        v["fever_confirmed"] = v["fever_confirmed"].map({1: "Fever", 0: "No fever"})
        st.dataframe(v.rename(columns={"day": "Date", "doctor": "Doctor", "fever_confirmed": "Fever (doctor)",
                                       "treatment": "Treatment", "remarks": "Remarks"}),
                     hide_index=True, use_container_width=True)
    else:
        st.caption("No visits yet.")


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
def select_room(n):
    st.session_state.selected_room = n


def mortality_banner():
    s = mortality_stats()
    if s["rate"] is not None and s["rate"] > BENCHMARK:
        st.error(f"Mortality rate is {s['rate']:.1%} ({s['deceased']} of {s['total']} outcomes), "
                 f"above the {BENCHMARK:.0%} benchmark.")


def page_rooms(role, user):
    if role == "doctor" and promote_visited(user):
        st.rerun()
    today_d, rooms = load_rooms_cached()
    if role in ("doctor", "admin"):
        mortality_banner()
    counts = {s: sum(1 for r in rooms.values() if r["state"] == s) for s in STATES}
    cols = st.columns(len(STATES))
    for col, s in zip(cols, STATES):
        col.metric(STATES[s][0], counts[s])
    legend()

    filter_options = ["All rooms"] + [STATES[s][0] for s in STATES]
    default_filter = st.session_state.get("room_filter", "All rooms")
    if default_filter not in filter_options:
        default_filter = "All rooms"
    room_filter = st.radio(
        "Filter rooms", filter_options, index=filter_options.index(default_filter),
        horizontal=True, key="room_filter_radio", label_visibility="collapsed")
    st.session_state.room_filter = room_filter
    state_by_label = {STATES[s][0]: s for s in STATES}
    if room_filter == "All rooms":
        visible = list(range(1, TOTAL_ROOMS + 1))
    else:
        want = state_by_label[room_filter]
        visible = [n for n, info in rooms.items() if info["state"] == want]
    st.caption(f"Showing {len(visible)} of {TOTAL_ROOMS} rooms"
               + (f" · {room_filter}" if room_filter != "All rooms" else ""))

    sel = st.session_state.get("selected_room")
    css = []
    for n, info in rooms.items():
        _, bg, fg, _ = STATES[info["state"]]
        ring = "box-shadow:0 0 0 3px #7c5cff;" if n == sel else ""
        css.append(f".st-key-room_{n} button{{background:{bg} !important;color:{fg} !important;"
                   f"border:1px solid rgba(0,0,0,.2) !important;{ring}}}"
                   f".st-key-room_{n} button p{{color:{fg} !important;font-weight:600}}")
    st.markdown("<style>" + "".join(css) + "</style>", unsafe_allow_html=True)
    left, right = st.columns([1.35, 1])
    with left:
        if not visible:
            st.info(f"No rooms in “{room_filter}”.")
        else:
            per_row = 8
            for start in range(0, len(visible), per_row):
                chunk = visible[start:start + per_row]
                row = st.columns(per_row)
                for i, n in enumerate(chunk):
                    row[i].button(f"{n} {STATES[rooms[n]['state']][3]}", key=f"room_{n}",
                                  on_click=select_room, args=(n,), use_container_width=True)
    with right:
        if sel and rooms[sel]["patient"]:
            patient_panel(rooms[sel], role, user)
        elif sel and role == "admin":
            st.info(f"Room {sel} is vacant. Assign a patient name — the nurse still records the temperature.")
            with st.form(f"assign_room_{sel}", clear_on_submit=True):
                nm = st.text_input("Patient name")
                if st.form_submit_button("Assign this bed", type="primary"):
                    result(assign_bed(role, user, sel, nm))
        elif sel and role == "nurse":
            st.info(f"Room {sel} is vacant. Admit the patient with a name and a first temperature "
                    f"({FEVER_F} °F or above) from Admit patient.")
        elif sel:
            st.info(f"Room {sel} is vacant.")
        else:
            st.info("Select a room to see the patient.")


def load_rooms_cached():
    with db() as c:
        return load_rooms(c)


def page_needs_temp(role, user):
    today_d, rooms = load_rooms_cached()
    todo = [r for r in rooms.values() if r["state"] == "needs_temp"]
    st.subheader(f"Needs temperature today ({len(todo)})")
    if not todo:
        st.success("Every patient has a reading for today.")
        return
    st.caption("Type today's reading (°F) next to each room and press Save. Out-of-range values must be entered "
               "from the Rooms page so they can be confirmed.")
    df = pd.DataFrame([{"Room": r["room_no"], "Patient": r["patient"]["name"], "Day": r["day_no"],
                        "Last reading (°F)": r["last_temp"]["temp_f"] if r["last_temp"] else None,
                        "Today's reading (°F)": None} for r in sorted(todo, key=lambda r: r["room_no"])])
    v = st.session_state.get("editor_v", 0)
    edited = st.data_editor(df, hide_index=True, use_container_width=True, key=f"needs_editor_{v}",
                            disabled=["Room", "Patient", "Day", "Last reading (°F)"],
                            column_config={"Today's reading (°F)": st.column_config.NumberColumn(
                                format="%.1f", step=0.1, min_value=0.0)})
    if st.button("Save entered readings", type="primary"):
        ok, errs = 0, []
        for _, row in edited.iterrows():
            val = row["Today's reading (°F)"]
            if pd.isna(val):
                continue
            pid = rooms[int(row["Room"])]["patient"]["id"]
            kind, msg = record_temperature(role, user, pid, float(val), confirmed=False)
            if kind == "success":
                ok += 1
            else:
                errs.append(f"Room {int(row['Room'])}: {msg}")
        if ok:
            flash("success", f"Saved {ok} reading(s).")
        for e in errs:
            flash("error", e)
        if not ok and not errs:
            flash("warning", "Nothing to save. Enter at least one reading.")
        st.session_state.editor_v = v + 1
        st.rerun()


def page_assign(role, user):
    today_d, rooms = load_rooms_cached()
    vacant = [n for n, r in rooms.items() if r["state"] == "vacant"]
    st.subheader("Assign a patient to a vacant bed")
    st.caption("Name only. The room shows as Needs temperature until a nurse records today's reading. "
               "Nurses can also admit someone themselves with a name and a first temperature.")
    if not vacant:
        st.warning("All 74 rooms are occupied.")
        return
    with st.form("assign_form", clear_on_submit=True):
        room = st.selectbox("Vacant room", vacant)
        name = st.text_input("Patient name")
        if st.form_submit_button("Assign bed", type="primary"):
            res = assign_bed(role, user, room, name)
            if res[0] == "success":
                st.session_state.selected_room = room
            result(res)


def page_admit(role, user):
    today_d, rooms = load_rooms_cached()
    vacant = [n for n, r in rooms.items() if r["state"] == "vacant"]
    st.subheader("Admit a new patient")
    if not vacant:
        st.warning("All 74 rooms are occupied. A room becomes vacant only after admin confirms a discharge or death.")
        return
    st.caption(f"Patients are admitted only with a fever ({FEVER_F} °F / 38 °C or above). "
               "The admission date is Day 0 and this is their first reading.")
    with st.form("admit_form", clear_on_submit=True):
        room = st.selectbox("Vacant room", vacant)
        name = st.text_input("Patient name")
        f, conf = temp_inputs("admit")
        if st.form_submit_button("Admit patient", type="primary"):
            res = admit_patient(role, user, room, name, f, conf)
            if res[0] == "success":
                st.session_state.selected_room = room
            result(res)


def page_ready_doctor(role, user):
    if promote_visited(user):
        st.rerun()
    today_d, rooms = load_rooms_cached()
    ready = [r for r in rooms.values() if r["state"] == "ready_doctor"]
    eligible = [r for r in rooms.values() if r["state"] == "visited" and r["streak"] >= CURE_DAYS]
    waiting = sum(1 for r in rooms.values() if r["state"] == "needs_temp")
    c1, c2, c3 = st.columns(3)
    c1.metric("Ready for doctor", len(ready))
    c2.metric("Eligible for discharge", len(eligible))
    c3.metric("Still waiting for temperature", waiting)
    mortality_banner()
    v = st.session_state.get("tbl_v", 0)
    chosen = None

    st.subheader("Ready for doctor (today's temperature taken, not yet visited)")
    if ready:
        df = pd.DataFrame([{"Room": r["room_no"], "Patient": r["patient"]["name"], "Day": r["day_no"],
                            "Today (°F)": r["today_temp"]["temp_f"],
                            "System flag": "Fever" if r["today_temp"]["fever_flag"] else "No fever",
                            "Streak": f"{r['streak']} of {CURE_DAYS}"}
                           for r in sorted(ready, key=lambda r: -r["today_temp"]["temp_f"])])
        ev = st.dataframe(df, hide_index=True, use_container_width=True, on_select="rerun",
                          selection_mode="single-row", key=f"ready_table_{v}")
        if ev.selection.rows:
            chosen = int(df.iloc[ev.selection.rows[0]]["Room"])
    else:
        st.success("No patients are waiting for you right now.")

    st.subheader("Visited today and eligible for discharge (3 fever-free days)")
    if eligible:
        df2 = pd.DataFrame([{"Room": r["room_no"], "Patient": r["patient"]["name"], "Day": r["day_no"],
                             "Streak": f"{r['streak']} of {CURE_DAYS}"}
                            for r in sorted(eligible, key=lambda r: r["room_no"])])
        ev2 = st.dataframe(df2, hide_index=True, use_container_width=True, on_select="rerun",
                           selection_mode="single-row", key=f"elig_table_{v}")
        if chosen is None and ev2.selection.rows:
            chosen = int(df2.iloc[ev2.selection.rows[0]]["Room"])
    else:
        st.caption("No visited patients have reached 3 fever-free days yet.")

    if chosen is None:
        chosen = st.session_state.get("doc_focus")
    st.divider()
    if chosen and rooms[chosen]["patient"]:
        patient_panel(rooms[chosen], role, user)
    else:
        st.caption("Select a row to review the patient.")


def page_queue(role, user):
    today_d, rooms = load_rooms_cached()
    q = [r for r in rooms.values() if r["state"] in ("pending_discharge", "pending_removal")]
    st.subheader(f"Discharge and removal queue ({len(q)})")
    mortality_banner()
    if not q:
        st.success("Nothing waiting for confirmation.")
        return
    for r in sorted(q, key=lambda r: r["patient"]["marked_at"] or ""):
        p = r["patient"]
        what = "Discharge" if r["state"] == "pending_discharge" else "Death"
        a, b, c = st.columns([3, 3, 2])
        a.markdown(f"**Room {p['room_no']}** · {p['name']}")
        b.markdown(f"{state_chip(r['state'])}<br><small>Marked by {p['marked_by']} at {p['marked_at'][:16]}</small>",
                   unsafe_allow_html=True)
        if c.button(f"Confirm {what.lower()}", key=f"q_{p['id']}", type="primary"):
            result(confirm_outcome(role, user, p["id"]))
        st.divider()


def page_mortality(role, user):
    s = mortality_stats()
    st.subheader("Mortality dashboard")
    if s["rate"] is None:
        st.info("No confirmed outcomes yet.")
    elif s["rate"] > BENCHMARK:
        st.error(f"Mortality rate {s['rate']:.1%} is ABOVE the {BENCHMARK:.0%} benchmark. Review treatment quality.")
    else:
        st.success(f"Mortality rate {s['rate']:.1%} is within the {BENCHMARK:.0%} benchmark.")
    c = st.columns(4)
    c[0].metric("Mortality rate", f"{s['rate']:.1%}" if s["rate"] is not None else "n/a",
                delta=f"benchmark {BENCHMARK:.0%}", delta_color="off")
    c[1].metric("Success rate", f"{1 - s['rate']:.1%}" if s["rate"] is not None else "n/a",
                delta=f"benchmark {1 - BENCHMARK:.0%}", delta_color="off")
    c[2].metric("Discharged", s["discharged"])
    c[3].metric("Deaths", s["deceased"])
    st.caption(f"Rate = deaths / (confirmed discharges + confirmed deaths) = {s['deceased']} / {s['total']}. "
               f"Patients still in treatment ({s['in_treatment']}) and outcomes waiting for admin ({s['pending']}) "
               "are not counted yet.")
    st.bar_chart(pd.DataFrame({"Patients": [s["discharged"], s["deceased"]]}, index=["Discharged", "Deceased"]),
                 height=220)


def page_staff(role, user):
    st.subheader("Staff accounts and login log")
    with db() as c:
        users = pd.read_sql_query("SELECT username, role, active, first_seen, last_login, login_count FROM users "
                                  "ORDER BY role, username", c)
        log = pd.read_sql_query("SELECT logged_in_at AS 'When', username AS User, role AS Portal FROM login_log "
                                "ORDER BY id DESC LIMIT 50", c)
    st.dataframe(users.assign(active=users["active"].map({1: "active", 0: "deactivated"})).rename(
        columns={"username": "User", "role": "Portal", "active": "Status", "first_seen": "First seen",
                 "last_login": "Last login", "login_count": "Logins"}), hide_index=True, use_container_width=True)
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Activate / deactivate**")
        target = st.selectbox("Account", users["username"].tolist(), key="staff_target")
        row = users[users["username"] == target].iloc[0]
        label = "Deactivate" if row["active"] else "Re-activate"
        if st.button(label, disabled=(target == user)):
            with db(write=True) as c:
                c.execute("UPDATE users SET active=? WHERE username=?", (0 if row["active"] else 1, target))
            flash("success", f"{target} {'deactivated' if row['active'] else 're-activated'}.")
            st.rerun()
        if target == user:
            st.caption("You cannot deactivate your own account.")
    with c2:
        st.markdown("**Add a staff account**")
        with st.form("add_user", clear_on_submit=True):
            nu = st.text_input("Username")
            nr = st.selectbox("Portal", ["nurse", "doctor", "admin"])
            if st.form_submit_button("Add"):
                nu = nu.strip().lower()
                if not nu:
                    flash("error", "Enter a username.")
                else:
                    with db(write=True) as c:
                        cur = c.execute("INSERT OR IGNORE INTO users(username, role, first_seen) VALUES(?,?,?)",
                                        (nu, nr, now_s()))
                    flash("success" if cur.rowcount else "error",
                          f"{nu} added as {nr}." if cur.rowcount else "That username already exists.")
                    st.rerun()
    st.markdown("**Recent logins**")
    st.dataframe(log, hide_index=True, use_container_width=True)


PAGES = {
    "nurse": {"Rooms": page_rooms, "Needs temperature": page_needs_temp, "Admit patient": page_admit},
    "doctor": {"Rooms": page_rooms, "Ready for doctor": page_ready_doctor, "Mortality": page_mortality},
    "admin": {"Rooms": page_rooms, "Assign bed": page_assign, "Discharge queue": page_queue,
              "Mortality": page_mortality, "Staff & logins": page_staff},
}

# --------------------------------------------------------------------------- #
# Login
# --------------------------------------------------------------------------- #
PORTALS = {
    "nurse": ("🩹 Nurse", "Record temperatures and admit patients"),
    "doctor": ("🩺 Doctor", "Review patients, record treatment, decide outcomes"),
    "admin": ("🗂 Admin", "Confirm discharges, free rooms, track mortality"),
}


def do_login(portal, username):
    username = username.strip().lower()
    with db(write=True) as c:
        row = c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        if row and not row["active"]:
            return "This account was deactivated by admin."
        if row and STRICT_ROLE_PER_USERNAME and row["role"] != portal:
            return f"'{username}' belongs to the {row['role']} portal. Each portal accepts only its own staff."
        if row is None:
            c.execute("INSERT INTO users(username, role, first_seen, login_count) VALUES(?,?,?,0)",
                      (username, portal, now_s()))
        c.execute("UPDATE users SET last_login=?, login_count=login_count+1 WHERE username=?", (now_s(), username))
        c.execute("INSERT INTO login_log(username, role, logged_in_at) VALUES(?,?,?)", (username, portal, now_s()))
    st.session_state.user = {"name": username, "role": portal}
    st.session_state.pop("portal", None)
    return None


def login_screen():
    st.title("Quarantine & Treatment Centre")
    st.caption("Prototype · 74 rooms · choose your portal. Any username and any password will work.")
    portal = st.session_state.get("portal")
    if not portal:
        cols = st.columns(3)
        for col, (key, (title, desc)) in zip(cols, PORTALS.items()):
            with col:
                st.markdown(f"#### {title}")
                st.caption(desc)
                if st.button(f"Log in as {key}", key=f"portal_{key}", use_container_width=True, type="primary"):
                    st.session_state.portal = key
                    st.rerun()
        st.caption("Suggested demo usernames: nurse1, doctor1, admin1 (or type your own).")
        return
    st.subheader(f"{PORTALS[portal][0]} portal")
    with st.form("login_form"):
        u = st.text_input("Username")
        pw = st.text_input("Password", type="password", help="Prototype: anything works")
        go = st.form_submit_button("Log in", type="primary")
    if go:
        if not u.strip() or not pw:
            st.error("Enter a username and a password (any password works in this prototype).")
        else:
            err = do_login(portal, u)
            if err:
                st.error(err)
            else:
                st.rerun()
    if st.button("← Back to portals"):
        st.session_state.pop("portal", None)
        st.rerun()


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def sidebar(user):
    with st.sidebar:
        st.markdown(f"**{user['name']}**  \n{user['role'].title()} portal")
        with db() as c:
            today_d = app_today(c)
        st.caption(f"App date (demo): {today_d.strftime('%a %d %b %Y')}")
        page = st.radio("Go to", list(PAGES[user["role"]]), key="nav")
        if st.button("🔄 Refresh"):
            st.rerun()
        with st.expander("Demo controls"):
            st.caption("Prototype only. Moves the app's 'today' forward so multi-day cases can be tried.")
            if st.button("Next day ▶"):
                with db(write=True) as c:
                    c.execute("UPDATE settings SET value=CAST(value AS INTEGER)+1 WHERE key='offset_days'")
                flash("success", "Moved to the next day. Rooms without a reading yesterday lost their streak.")
                st.rerun()
            ok = st.checkbox("Confirm reset")
            if st.button("Reset demo data", disabled=not ok):
                reset_demo()
                st.session_state.pop("selected_room", None)
                flash("success", "Demo data and date restored.")
                st.rerun()
        if st.button("Log out"):
            for k in ("user", "portal", "selected_room", "nav"):
                st.session_state.pop(k, None)
            st.rerun()
    return page


def main():
    st.set_page_config(page_title="Quarantine Centre", page_icon="🏥", layout="wide")
    ensure_db()
    user = st.session_state.get("user")
    if not user:
        login_screen()
        return
    with db() as c:   # account may have been deactivated while logged in
        row = c.execute("SELECT active FROM users WHERE username=?", (user["name"],)).fetchone()
    if row is not None and not row["active"]:
        st.session_state.pop("user", None)
        st.error("Your account was deactivated by admin.")
        return
    page = sidebar(user)
    st.title(f"{page}")
    show_flash()
    PAGES[user["role"]][page](user["role"], user["name"])


main()