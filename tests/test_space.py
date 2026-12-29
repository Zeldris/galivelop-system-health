import unittest
from datetime import datetime, timezone

from gvsh.areas import Area, AreaClass, AreaUsage, Owner, OwnerKind, Survey
from gvsh.platforms import Space
from gvsh.space import render
from gvsh.texts import Texts

PERSON = Owner(OwnerKind.PERSON)


def disk(target, used):
    return Space(target=target, total=10_000, used=used, available=10_000 - used, read_only=False, inodes_total=0, inodes_available=0)


def usage(path, size, on="/data", unread=0, area_class=AreaClass.PERSONAL):
    return AreaUsage(Area(path, PERSON, area_class), on, size, unread)


def page(language="en", disks=(), areas=()):
    found = Survey(datetime(2026, 1, 1, tzinfo=timezone.utc), None, tuple(disks), tuple(areas), (), (), ())
    return render(found, Texts(language))


class SpaceTextTest(unittest.TestCase):
    def test_what_is_not_shared_out(self):
        for language, text in (
            ("es", "sin repartir: sitios que no se miran, sin permiso o del propio sistema de archivos"),
            ("en", "not shared out: places not looked at, without permission or of the filesystem itself"),
        ):
            with self.subTest(language):
                shown = page(language, [disk("/data", 900)], [usage("/data/a", 100)])
                self.assertIn(f"800 B  {text}", shown)

    def test_disk_without_areas(self):
        self.assertIn("900 B  not shared out", page(disks=[disk("/", 900)]))
        self.assertNotIn("not shared out", page(disks=[disk("/", 0)]))

    def test_areas_over_what_is_used(self):
        for language, text in (("es", "las zonas suman más de lo usado:"), ("en", "the areas add up to more than")):
            with self.subTest(language):
                self.assertIn(text, page(language, [disk("/data", 100)], [usage("/data/a", 300)]))
                self.assertNotIn(text, page(language, [disk("/data", 300)], [usage("/data/a", 300)]))

    def test_area_that_is_not_entered(self):
        remote = usage("/data/net", 0, on=None, unread=1, area_class=None)
        for language, text, more, empty in (
            ("es", "/data/net: está en red o en un disco que no se mira", "ocupa más", "sin clasificar"),
            ("en", "/data/net: it is on the network or on a disk that is not looked at", "takes more", "not classified"),
        ):
            with self.subTest(language):
                shown = page(language, areas=[usage("/data/a", 100), remote])
                self.assertIn(text, shown)
                self.assertNotIn(more, shown)
                self.assertNotIn(empty, shown)
                self.assertNotIn(Texts(language)("space.classes"), page(language, areas=[remote]))


if __name__ == "__main__":
    unittest.main()
