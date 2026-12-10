import unittest

from mixsplit import audio, dedupe, tracklist, youtube


class TracklistTests(unittest.TestCase):
    def test_formats(self):
        cases = {
            "0:00 We need a little christmas": (0, "We need a little christmas"),
            "[00:17:46]  -  06 Christmas (Baby Please Come Home) ": (1066, "Christmas (Baby Please Come Home)"),
            "[1:37:20](https://www.youtube.com/watch?v=x&t=5840s) The First Noel (<- sounds cut)": (5840, "The First Noel"),
            "46:47 Am Weihnachtsbaum die Lichter brennen  ": (2807, "Am Weihnachtsbaum die Lichter brennen"),
            "3. 4:21 - Song Three": (261, "Song Three"),
            "12:05 – Let It Snow!": (725, "Let It Snow!"),
        }
        for line, (start, title) in cases.items():
            e = tracklist.parse_line(line)
            self.assertIsNotNone(e, line)
            self.assertEqual((e.start, e.title), (start, title), line)

    def test_ignores_prose(self):
        for line in ["Thanks for watching!", "Merry Christmas 2025 at 10:00 sharp", ""]:
            self.assertIsNone(tracklist.parse_line(line), line)

    def test_sorted_and_detected(self):
        es = tracklist.parse("2:00 B\n0:00 A\nhello\n4:00 C")
        self.assertEqual([e.title for e in es], ["A", "B", "C"])
        self.assertTrue(tracklist.looks_like_tracklist(es))


class DedupeTests(unittest.TestCase):
    def test_same(self):
        for a, b in [("Let It Snow!", "Let It Snow! Let It Snow!"),
                     ("Mary's Boy Child", "Marys Boychild"),
                     ("It's Beginning To Look Like Christmas", "It's Beginning to Look a Lot Like Christmas"),
                     ("White Christmas", "Dreaming Of A White Christmas"),
                     ("Herbei, o ihr Gläub'gen", "Herbei, o ihr Gläubigen"),
                     ("Joseph, lieber Joseph mein", "Josef, lieber Josef mein"),
                     ("Morgen, Kinder, wird's was geben", "Morgen, Kinder, wird’s was geben")]:
            self.assertTrue(dedupe.same_song(a, b), (a, b))

    def test_different(self):
        for a, b in [("Merry Christmas", "Merry christmas darling"),
                     ("The most wonderful day of the year", "It's the Most Wonderful Time of the Year"),
                     ("Jingle Bells", "Jingle Bell Rock"),
                     ("Stille Nacht, heilige Nacht", "Silent Night"),
                     ("Morgen, Kinder, wird's was geben", "Morgen kommt der Weihnachtsmann")]:
            self.assertFalse(dedupe.same_song(a, b), (a, b))


class PlanTests(unittest.TestCase):
    def test_snap_drop_and_trim(self):
        es = tracklist.parse("0:00 A\n3:00 B\n6:00 C\n9:00 D\n70:00 Beyond")
        gaps = [(181.0, 183.0), (358.0, 359.0), (600.0, 600.4), (750.0, 751.0)]  # C 1.5 s early; 600 s: quiet bar
        tracks = audio.plan(es, total=60 * 60, gaps=gaps)
        self.assertEqual([t.title for t in tracks], ["A", "B", "C", "D", audio.REST])
        self.assertAlmostEqual(tracks[1].start, 182.0)
        self.assertAlmostEqual(tracks[2].start, 358.5)
        self.assertAlmostEqual(tracks[3].end, 750.5)                 # looped tail cut off
        self.assertEqual((tracks[4].start, tracks[4].end), (750.5, 3600))
        self.assertTrue(any("Beyond" in n for n in tracks[-1].notes))

    def test_tiny_piece_is_merged(self):
        tracks = audio.plan(tracklist.parse("0:00 A\n3:00 B\n3:10 C\n6:00 D"), 540, [])
        # "B" lasts only 10 s: it is glued to A, and C keeps its own title
        self.assertEqual([t.title for t in tracks], ["A", "C", "D"])
        self.assertEqual(tracks[0].end, 190)


class BrokenTrackTests(unittest.TestCase):
    def test_mostly_silent_track_is_flagged(self):
        es = tracklist.parse("0:00 A\n3:00 B\n6:00 C")
        gaps = [(360 + i * 10 + 3, 360 + i * 10 + 10) for i in range(18)]   # 3 s sound, 7 s silence
        tracks = audio.plan(es, total=540, gaps=gaps)
        self.assertGreater(tracks[2].silent, 0.6)
        self.assertTrue(any("silence" in n for n in tracks[2].notes))
        self.assertEqual(tracks[0].silent, 0)


class NameTests(unittest.TestCase):
    def test_album_name(self):
        self.assertEqual(youtube.album_name("🎄 Alte deutsche Weihnachtslieder 🎶 30 Klassiker"),
                         "Alte deutsche Weihnachtslieder")
        self.assertEqual(youtube.safe_name('AC/DC: "Live"? <2024>.'), "ACDC Live 2024")


if __name__ == "__main__":
    unittest.main()


class Suggest(unittest.TestCase):
    def test_finds_dips_between_loud_parts(self):
        import array, math
        rate = audio.RATE
        def tone(sec, amp):
            return [int(amp * math.sin(i * 0.9)) for i in range(int(sec * rate))]
        # three "songs" of 100 s with 1.5 s fades to near-silence between them
        s = tone(100, 8000) + tone(1.5, 40) + tone(100, 8000) + tone(1.5, 40) + tone(100, 8000)
        sug = audio.suggest_cuts(array.array("h", s))
        top = sorted(x["t"] for x in sug[:2])
        self.assertAlmostEqual(top[0], 100.75, delta=1.0)
        self.assertAlmostEqual(top[1], 202.25, delta=1.0)


class Loop(unittest.TestCase):
    def test_finds_where_the_mix_starts_over(self):
        import array, random
        rnd = random.Random(7)
        amps = [rnd.choice([500, 2000, 6000, 12000]) for _ in range(700)]   # one level per second
        once = [a if i % 2 else -a for a in amps for i in range(audio.RATE)]
        self.assertAlmostEqual(audio.find_loop(array.array("h", once + once)), 700, delta=0.5)
        self.assertIsNone(audio.find_loop(array.array("h", once + once[::-1])))
