"""Alles noch einmal, aber mit der NAS dazwischen: Was das Fenster sieht und tut, darf sich nicht unterscheiden."""
import unittest

from tests import test_oberflaeche, test_server
from tests.test_vermittler import RelayBase


class AnswerTests(RelayBase, test_server.AnswerTests):
    pass


class GuardTests(RelayBase, test_server.GuardTests):
    pass


class StartTests(RelayBase, test_oberflaeche.StartTests):
    pass


class SmallWindowTests(RelayBase, test_oberflaeche.SmallWindowTests):
    pass


class DraftTests(RelayBase, test_oberflaeche.DraftTests):
    pass


class InboxTests(RelayBase, test_oberflaeche.InboxTests):
    pass


class NewBrainTests(RelayBase, test_oberflaeche.NewBrainTests):
    pass


class RunPageTests(RelayBase, test_oberflaeche.RunPageTests):
    pass


class UndoTests(RelayBase, test_oberflaeche.UndoTests):
    pass


class SmallThingsTests(RelayBase, test_oberflaeche.SmallThingsTests):
    pass


if __name__ == "__main__":
    unittest.main()
