"""Drop every PaySplit table and recreate an empty database.

Usage:  python reset_db.py --yes

This is deliberately destructive, so it refuses to run without --yes.
The database may be recreated because there are no real users yet.
"""

import sys

from app import create_app
from models import db


def main():
    if "--yes" not in sys.argv:
        print("Refusing to drop the database without --yes.")
        print("Run: python reset_db.py --yes")
        return 1

    app = create_app()
    with app.app_context():
        db.drop_all()
        db.create_all()
        tables = sorted(db.metadata.tables)
        print("Database reset. Created {} tables:".format(len(tables)))
        for name in tables:
            print("  - " + name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
