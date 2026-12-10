# Quarantine & Treatment Centre

Streamlit + SQLite prototype for a 74-room virus quarantine and treatment facility.

Nurses record one temperature per patient per day and can admit a febrile patient. Admins can place a name on a vacant bed (the nurse still records the temperature). Doctors review patients after the reading is in. A visit with 3 consecutive fever-free days is sent to the discharge queue automatically. Admins confirm discharge or death and free the room. Mortality is tracked against a 15% benchmark.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```

Open the URL Streamlit prints (usually http://localhost:8501).

The database file `quarantine_demo.db` is created next to `app.py` on first launch and filled with demo patients. Set `QDB_PATH` if you want the file somewhere else.

## Demo login

Pick a portal, then any password. Suggested usernames:

| Portal | Username |
| --- | --- |
| Nurse | `nurse1` |
| Doctor | `doctor1` |
| Admin | `admin1` |

A new username is created on first login and stays on that portal.

## What each portal can do

- **Nurse** — room grid, record today’s temperature, correct it once, admit a patient (name + temperature of 100.4°F or above).
- **Doctor** — patients who already have today’s temperature, save a visit (treatment required only if fever), automatic ready-for-discharge after 3 fever-free days, record a death.
- **Admin** — assign a name to a vacant bed, confirm discharge or death, mortality dashboard, staff accounts.

Use **Next day** in the sidebar to move the demo date forward. **Reset demo data** restores the seed.

## Notes

- Temperatures are stored in °F.
- One reading per patient per calendar day.
- Day 0 (admission) does not count toward the 3 fever-free days.
- This is a prototype: passwords are not checked.
