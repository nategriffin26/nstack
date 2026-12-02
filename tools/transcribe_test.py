"""Tests for transcribe.py's join of recognised words to speaker turns: python3 -m unittest transcribe_test"""
import unittest

from transcribe import assign_speakers, number_speakers, transcript_lines


def word(text, start, end):
    return {"word": text, "start": start, "end": end}


class AssignSpeakers(unittest.TestCase):
    def test_word_takes_the_turn_it_overlaps_most(self):
        """Bug: a word straddling a speaker change goes to whichever turn started first."""
        turns = [(0.0, 5.2, "A"), (5.0, 9.0, "B")]
        got = assign_speakers([word("hi", 4.9, 5.1), word("yes", 5.1, 5.6)], turns)
        self.assertEqual([w["speaker"] for w in got], ["A", "B"])

    def test_word_in_a_long_silence_gets_the_nearest_speaker(self):
        """Bug: a word in a gap longer than any turn, or after the last turn, gets no speaker; or
        it goes to a short turn that started last instead of the long turn that ended last."""
        turns = [(0.0, 1.0, "A"), (30.0, 31.0, "B")]
        got = assign_speakers([word("um", 10.0, 10.2), word("bye", 28.0, 28.3), word("ok", 50.0, 50.2)], turns)
        self.assertEqual([w["speaker"] for w in got], ["A", "B", "B"])
        got = assign_speakers([word("so", 25.0, 25.2)], [(0.0, 10.0, "A"), (9.0, 9.1, "B")])
        self.assertEqual([w["speaker"] for w in got], ["A"])

    def test_transcript_numbers_speakers_by_first_word_and_groups_turns(self):
        """Bug: diarizer IDs leak into the transcript, or every word becomes its own line."""
        words = number_speakers([{**word("Hey", 61.0, 61.2), "speaker": "spk3"},
                                 {**word("there", 61.2, 61.5), "speaker": "spk3"},
                                 {**word("Hi", 62.0, 62.3), "speaker": "spk0"}])
        self.assertEqual(transcript_lines(words), ["[01:01] Speaker 1: Hey there", "[01:02] Speaker 2: Hi"])


if __name__ == "__main__":
    unittest.main()
