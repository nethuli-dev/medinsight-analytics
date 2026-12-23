"""About this dashboard: the former landing page, kept unchanged and reached from the sidebar's About panel.

It explains how the dashboard works, lists the eight sections with their sources, repeats the analytical caveats
and checks that every registered report file is present. The content lives in app.overview(), next to the section
registry it describes; app.py runs its navigation only as the main script, so importing it here has no side effects.
Like the other pages, this one renders only when Streamlit runs it, so tests can import it.
"""

from __future__ import annotations

from dashboard import app

if __name__ == "__main__":
    app.overview()
