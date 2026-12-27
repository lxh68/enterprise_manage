import unittest
from modules.marketing.email_copy import body_copy, lenient_body_copy


class BodyCopyTests(unittest.TestCase):
    def test_main_body_preserves_paragraphs_and_optional_short_closing(self):
        content = body_copy({'subject':'A relevant question','intro':'Verified business fact.\n\nOne cooperation question.'})
        self.assertEqual(content, {'subject':'A relevant question','intro':'Verified business fact.\n\nOne cooperation question.','closing':''})

    def test_previous_split_fields_become_body_and_decorative_copy_is_ignored(self):
        content = body_copy({'subject':'Question','intro':'Verified company business.',
                             'fit_reason':'One relevant support angle.','next_step':'Which application should we discuss?',
                             'closing':'Thank you.','hero_title':'Unwanted long headline','cta_label':'Unwanted long button'})
        self.assertEqual(content['intro'], 'Verified company business.\n\nOne relevant support angle.\n\nWhich application should we discuss?')
        self.assertEqual(set(content), {'subject','intro','closing'})

    def test_repeated_body_segments_are_not_appended_again(self):
        self.assertEqual(body_copy({'subject':'Question','intro':'Business fact.\n\nOne question?',
                                    'fit_reason':'Business fact.','next_step':'One question?'})['intro'],
                         'Business fact.\n\nOne question?')

    def test_invalid_or_excessive_copy_is_rejected_without_silent_truncation(self):
        for value in ({}, {'subject':'a\nb','intro':'body'}, {'subject':'Question','intro':'x'*2201},
                      {'subject':'Question','intro':'body','closing':'x'*121}):
            with self.subTest(value=str(value)[:50]), self.assertRaises(ValueError):body_copy(value)

    def test_lenient_copy_keeps_usable_text_and_names_problems(self):
        copy, notes = lenient_body_copy({'subject':'x'*120, 'intro':'Verified fact.\n\nOne question?',
                                         'fit_reason':None, 'closing':'x'*130})
        self.assertEqual(len(copy['subject']), 90)
        self.assertEqual(copy['intro'], 'Verified fact.\n\nOne question?')
        self.assertEqual(len(copy['closing']), 120)
        self.assertEqual(len(notes), 2)

    def test_lenient_copy_never_raises_on_unusable_response(self):
        for value in ({}, 'not-a-dict', {'subject':'Q','intro':'x'*4000}):
            with self.subTest(value=str(value)[:40]):
                copy, notes = lenient_body_copy(value)
                self.assertTrue(notes)
                self.assertLessEqual(len(copy['intro']), 2200)
                self.assertEqual(set(copy), {'subject','intro','closing'})
        # A newline in the subject is normalised quietly, not reported.
        copy, notes = lenient_body_copy({'subject':'a\nb','intro':'body'})
        self.assertEqual(copy['subject'], 'a b')
        self.assertEqual(notes, [])

    def test_lenient_copy_reports_missing_body(self):
        copy, notes = lenient_body_copy({'subject':'Question','intro':'   '})
        self.assertEqual(copy['intro'], '')
        self.assertTrue(any('正文' in note for note in notes))
