"""Opening a card stays quick however long the world's history grows (atlas.service.recent_log)."""
def test_a_cards_undo_hint_reads_the_history_once_per_change():
    from atlas import service

    class Store:
        db, calls = "x", []

        def __init__(self):
            self.head = "c1"

        def log(self, branch, n):
            self.calls.append(n)
            if n == 1:
                return [{"commit": self.head, "message": "", "timestamp": 0}]
            return [{"commit": self.head, "message": "[dm] Edited Greywater: population", "timestamp": 0}]

    st = Store()
    assert service.last_edit(st, "main", "Greywater")["fields"] == "population"
    assert service.last_edit(st, "main", "Greywater") and st.calls.count(service.EDIT_LOG) == 1   # cached
    st.head = "c2"                                                                                 # a new save
    service.last_edit(st, "main", "Greywater")
    assert st.calls.count(service.EDIT_LOG) == 2
