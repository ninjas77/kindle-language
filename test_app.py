import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app


def kindle_file(context="A quietly luminous room."):
    with tempfile.NamedTemporaryFile(suffix=".db") as file:
        con = sqlite3.connect(file.name)
        con.executescript("""
            CREATE TABLE WORDS (id TEXT, word TEXT, stem TEXT, lang TEXT, category INTEGER);
            CREATE TABLE LOOKUPS (word_key TEXT, book_key TEXT, usage TEXT, timestamp INTEGER);
            CREATE TABLE BOOK_INFO (id TEXT, title TEXT);
            INSERT INTO WORDS VALUES ('w1', 'luminous', 'luminous', 'en', 0);
            INSERT INTO BOOK_INFO VALUES ('b1', 'The Night Book');
        """)
        con.execute("INSERT INTO LOOKUPS VALUES ('w1','b1',?,1700000000000)", (context,))
        con.commit()
        con.close()
        return Path(file.name).read_bytes()


class AppTests(unittest.TestCase):
    def test_repeat_import_preserves_learning_and_refreshes_context(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(app, "DATA", Path(directory)), patch.object(app, "DB", Path(directory) / "learning.db"):
                self.assertEqual(app.import_vocab(kindle_file())["added"], 1)
                with app.connect() as con:
                    con.execute("UPDATE words SET meaning='giving off light', repetitions=3, due_at='2030-01-01T00:00:00+00:00' WHERE kindle_id='w1'")
                result = app.import_vocab(kindle_file("The luminous moon shone."))
                self.assertEqual(result["updated"], 1)
                with app.connect() as con:
                    row = con.execute("SELECT * FROM words").fetchone()
                    self.assertEqual(row["meaning"], "giving off light")
                    self.assertEqual(row["repetitions"], 3)
                    self.assertEqual(row["context"], "The luminous moon shone.")
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM words").fetchone()[0], 1)

    def test_invalid_import_and_review_intervals(self):
        with self.assertRaises(ValueError):
            app.import_vocab(b"not a Kindle file")
        self.assertEqual(app.schedule(0, 2.5, 0, 0, "good")[0], 1)
        self.assertEqual(app.schedule(1, 2.5, 1, 0, "good")[0], 3)
        self.assertEqual(app.schedule(10, 2.5, 3, 0, "again")[4].seconds, 600)

    def test_usb_sync_finds_file_and_skips_unchanged_copy(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            kindle = root / "Kindle"
            vocabulary = kindle / "system" / "vocabulary"
            vocabulary.mkdir(parents=True)
            (vocabulary / "vocab.db").write_bytes(kindle_file())
            with patch.object(app, "DATA", root / "data"), patch.object(app, "DB", root / "data" / "learning.db"):
                first = app.sync_kindle_once([kindle])
                self.assertTrue(first["found"])
                self.assertEqual(first["added"], 1)
                second = app.sync_kindle_once([kindle])
                self.assertFalse(second["changed"])
                with app.connect() as con:
                    self.assertEqual(con.execute("SELECT COUNT(*) FROM words").fetchone()[0], 1)


if __name__ == "__main__":
    unittest.main()
