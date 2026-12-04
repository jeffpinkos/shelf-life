"""Session persistence. Connections and transaction boundaries belong to the service."""


class SessionDAO:
    def find_active_item(self, db, item_id):
        return db.execute(
            "SELECT id,status FROM items WHERE id=%s AND deleted_at IS NULL",
            (item_id,),
        ).fetchone()

    def insert(self, db, session_id, fields, timestamp):
        db.execute(
            """INSERT INTO sessions
               (id,item_id,occurred_on,minutes,amount,unit,position,notes,created_at,updated_at)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (session_id, fields["item_id"], fields["occurred_on"], fields["minutes"],
             fields["amount"], fields["unit"], fields["position"], fields["notes"],
             timestamp, timestamp),
        )

    def update_item_status(self, db, item_id, status, timestamp):
        db.execute(
            """UPDATE items SET status=%s,updated_at=%s,
               next_up=CASE WHEN %s IN ('completed','abandoned') THEN false ELSE next_up END
               WHERE id=%s""",
            (status, timestamp, status, item_id),
        )
