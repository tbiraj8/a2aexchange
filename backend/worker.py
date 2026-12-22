import time

from backend.main import connect, initialize
from backend.market import advance

if __name__ == "__main__":
    initialize()
    with connect() as db:
        db.autocommit = True
        while True:
            with db.transaction():
                worked = advance(db)
            if not worked:
                time.sleep(0.2)
