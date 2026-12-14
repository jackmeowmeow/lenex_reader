"""Batch-export regressions using invented swimmers and small LENEX meets."""
import json
import io
import html
import re
import tempfile
import unittest
import xml.etree.ElementTree as ET
from contextlib import redirect_stderr
from pathlib import Path

from export_wikipedia import main
from wikipedia_export import Meet, export_pages


class BatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.root = ET.Element('LENEX')
        self.meet = ET.SubElement(ET.SubElement(self.root, 'MEETS'), 'MEET',
                                  name='World Aquatics demo', course='SCM', city='Demo')
        session = ET.SubElement(ET.SubElement(self.meet, 'SESSIONS'), 'SESSION', date='2026-12-01')
        self.events = ET.SubElement(session, 'EVENTS')
        self.club = ET.SubElement(ET.SubElement(self.meet, 'CLUBS'), 'CLUB', nation='ITA')
        self.athletes = ET.SubElement(self.club, 'ATHLETES')
        self.path = self.folder / 'sample.xml'
        self.output = self.folder / 'pages'

    def event(self, id, number='1', code='FIN', previous=None, distance='100', relay='1'):
        attrs = dict(eventid=id, number=number, gender='M', round=code)
        if previous: attrs['preveventid'] = previous
        event = ET.SubElement(self.events, 'EVENT', attrs)
        ET.SubElement(event, 'SWIMSTYLE', distance=distance, relaycount=relay, stroke='FREE')
        return event

    def athlete(self, id, results=()):
        athlete = ET.SubElement(self.athletes, 'ATHLETE', athleteid=id, firstname='Demo', lastname='SWIMMER'+id)
        collection = ET.SubElement(athlete, 'RESULTS')
        for attrs in results: ET.SubElement(collection, 'RESULT', attrs)
        return athlete

    def write(self):
        ET.ElementTree(self.root).write(self.path, encoding='utf-8')
        return self.path

    def export(self, config=None):
        return export_pages(self.write(), self.output, config)

    def test_source_places_win_over_times_and_statuses_stay(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:51.00', place='1')])
        self.athlete('2', [dict(eventid='1', swimtime='00:00:50.00', place='2')])
        self.athlete('3', [dict(eventid='1', swimtime='00:00:00.00', place='-1', status='DNS')])
        report, pages = self.export()
        content = (self.output / pages[0]['filename']).read_text()
        results = content.split('=== Finale ===')[1]
        self.assertLess(results.index('Swimmer1'), results.index('Swimmer2'))
        self.assertIn('DNS', results)
        self.assertEqual(report['ranking_sources'], {'RESULT.place': 2, 'unranked': 1})
        self.assertEqual(report['exported_result_count'], 3)
        self.assertEqual(report['source_result_count'], 3)

    def test_unhandled_result_location_stops_export_with_clear_error(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        # A nonstandard meet-level collection must not silently lose a swim.
        ET.SubElement(ET.SubElement(self.meet, 'RESULTS'), 'RESULT',
                      eventid='1', swimtime='00:00:51.00', place='2')
        self.write()
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            result = main([str(self.path), '--output', str(self.output)])
        self.assertEqual(result, 1)
        self.assertIn('Unsupported result location: 1 of 2 RESULT records', stderr.getvalue())
        self.assertIn('event IDs: 1', stderr.getvalue())
        self.assertNotIn('Traceback', stderr.getvalue())
        self.assertFalse(self.output.exists())

    def test_completeness_failure_preserves_existing_output_when_overwriting(self):
        self.event('1')
        relay = ET.SubElement(ET.SubElement(self.club, 'RELAYS'), 'RELAY', number='1', gender='M')
        # A misplaced relay result was previously ignored by the batch reader.
        ET.SubElement(relay, 'RESULT', eventid='1', status='DNS')
        self.output.mkdir()
        sentinel = self.output / 'existing.wiki'
        sentinel.write_text('Existing reviewed draft')
        with self.assertRaisesRegex(ValueError, 'Unsupported result location'):
            export_pages(self.write(), self.output, overwrite=True)
        self.assertEqual(sentinel.read_text(), 'Existing reviewed draft')
        self.assertEqual(list(self.output.iterdir()), [sentinel])

    def test_source_count_includes_individual_relay_and_status_results(self):
        self.event('1')
        self.event('2', number='2', relay='4')
        self.athlete('1', [dict(eventid='1', status='DNS')])
        relay = ET.SubElement(ET.SubElement(self.club, 'RELAYS'), 'RELAY', number='1', gender='M')
        ET.SubElement(ET.SubElement(relay, 'RESULTS'), 'RESULT', eventid='2', status='DSQ')
        report, pages = self.export()
        self.assertEqual(report['source_result_count'], 2)
        self.assertEqual(report['result_count'], 2)
        self.assertEqual(report['exported_result_count'], 2)
        self.assertEqual(sum(p['result_count'] for p in pages), 2)

    def test_swimoff_places_and_actual_qualifiers(self):
        self.event('1', code='PRE')
        self.event('2', code='SOP', previous='1')
        self.event('3', code='FIN', previous='2')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='9'),
                           dict(eventid='2', swimtime='00:00:49.00', place='9'),
                           dict(eventid='3', swimtime='00:00:48.00', place='1')])
        self.athlete('2', [dict(eventid='1', swimtime='00:00:50.00', place='9'),
                           dict(eventid='2', swimtime='00:00:50.00', place='10')])
        _, pages = self.export()
        content = (self.output / pages[0]['filename']).read_text()
        heats = content.split('=== Batterie ===')[1].split('=== Spareggio')[0]
        self.assertEqual(heats.count('|| Q'), 1)
        self.assertIn('| 9 ||', content.split('=== Spareggio batterie ===')[1])
        self.assertEqual(len(pages), 1)

    def test_qualification_review_lists_non_starts_and_entry_only_cases(self):
        self.event('1', code='PRE')
        self.event('2', code='FIN', previous='1')
        for id, status in [('1', 'DNS'), ('2', 'WDR'), ('3', 'SICK'), ('4', ''), ('5', 'DSQ')]:
            self.athlete(id, [dict(eventid='1', swimtime='00:00:50.00', place=id),
                              dict(eventid='2', swimtime='00:00:49.00', place=id, status=status)])
        athlete = self.athlete('6', [dict(eventid='1', swimtime='00:00:51.00', place='6')])
        ET.SubElement(ET.SubElement(athlete, 'ENTRIES'), 'ENTRY', eventid='2')
        self.athlete('7', [dict(eventid='1', swimtime='00:00:52.00', place='7')])
        report, pages = self.export()
        cases = report['qualification_review']
        self.assertEqual([case['athlete_id'] for case in cases], ['1', '2', '3', '6'])
        self.assertEqual([case['next_round_status'] for case in cases], ['DNS', 'WDR', 'SICK', ''])
        self.assertEqual(cases[-1]['reason'], 'entry_without_result')
        self.assertTrue(all(case['from_event_id'] == '1' and case['next_event_id'] == '2' for case in cases))
        content = (self.output / pages[0]['filename']).read_text()
        heats = content.split('=== Batterie ===')[1].split('=== Finale ===')[0]
        self.assertEqual(heats.count('|| Q'), 6)
        self.assertIn('Passaggi di turno da verificare: 4', (self.output / 'index.html').read_text())
        self.assertEqual(report['exported_result_count'], 12)

    def test_qualification_review_follows_semifinal_before_final(self):
        self.event('1', code='PRE')
        self.event('2', code='SEM', previous='1')
        self.event('3', code='FIN', previous='2')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:51.00', place='1'),
                           dict(eventid='2', swimtime='00:00:50.00', place='1'),
                           dict(eventid='3', swimtime='00:00:00.00', status='DNS')])
        report, _ = self.export()
        self.assertEqual(len(report['qualification_review']), 1)
        self.assertEqual(report['qualification_review'][0]['from_event_id'], '2')

    def test_relay_qualification_review_uses_team_identity(self):
        self.event('1', code='PRE', relay='4')
        self.event('2', code='FIN', previous='1', relay='4')
        relay = ET.SubElement(ET.SubElement(self.club, 'RELAYS'), 'RELAY', number='1', gender='M')
        results = ET.SubElement(relay, 'RESULTS')
        ET.SubElement(results, 'RESULT', eventid='1', swimtime='00:03:00.00', place='1')
        ET.SubElement(results, 'RESULT', eventid='2', swimtime='00:00:00.00', status='WDR')
        report, _ = self.export()
        self.assertEqual(len(report['qualification_review']), 1)
        self.assertTrue(report['qualification_review'][0]['identity'].startswith('relay:'))
        self.assertEqual(report['qualification_review'][0]['next_round_status'], 'WDR')

    def test_timed_final_combines_results_and_resolves_global_heat_ids(self):
        first = self.event('1', code='TIM', distance='800')
        ET.SubElement(ET.SubElement(first, 'HEATS'), 'HEAT', heatid='h1', number='1')
        self.event('2', code='FHT', previous='1', distance='800')
        self.athlete('1', [dict(eventid='1', swimtime='00:08:00.00', place='2', heatid='h1', heat='9')])
        self.athlete('2', [dict(eventid='2', swimtime='00:07:59.00', place='1', heatid='h1')])
        report, pages = self.export()
        content = (self.output / pages[0]['filename']).read_text().split('=== Finale ===')[1]
        self.assertEqual(len(pages), 1)
        self.assertIn('Swimmer1', content)
        self.assertIn('Swimmer2', content)
        self.assertEqual(report['heat_reference_conflicts'][0]['resolved_heat'], '1')

    def test_relay_final_and_preliminary_only_medallists(self):
        self.event('1', code='PRE', relay='4')
        self.event('2', code='FIN', previous='1', relay='4')
        for id in ('1','2','3','4','5'): self.athlete(id)
        relays = ET.SubElement(self.club, 'RELAYS')
        for event_id, lineup in [('1', ['1','2','3','4']), ('2', ['1','2','3','5'])]:
            relay = ET.SubElement(relays, 'RELAY', number='1', gender='M')
            result = ET.SubElement(ET.SubElement(relay, 'RESULTS'), 'RESULT',
                                   eventid=event_id, swimtime='00:03:00.00', place='1')
            members = ET.SubElement(result, 'RELAYPOSITIONS')
            for i, id in enumerate(lineup,1):
                ET.SubElement(members, 'RELAYPOSITION', number=str(i), athleteid=id)
        report, pages = self.export()
        content = (self.output / pages[0]['filename']).read_text()
        podium = content.split('== Podio ==')[1].split('== Programma ==')[0]
        self.assertIn("''[[Demo Swimmer4]]*''", podium)
        final = content.split('=== Finale ===')[1]
        self.assertIn('Swimmer5', final)
        self.assertNotIn('Swimmer4', final)
        self.assertEqual(report['relay_page_count'], 1)
        self.assertEqual(report['relay_result_count'], 2)

    def test_standard_ranking_and_tie_fallback(self):
        event = self.event('1')
        rankings = ET.SubElement(ET.SubElement(ET.SubElement(event, 'AGEGROUPS'), 'AGEGROUP'), 'RANKINGS')
        ET.SubElement(rankings, 'RANKING', resultid='r1', place='2', medal='SILVER')
        self.athlete('1', [dict(eventid='1', resultid='r1', swimtime='00:01:00.00')])
        report, _ = self.export()
        self.assertEqual(report['ranking_sources'], {'RANKING':1})
        # A separate meet without places uses competition ranks for ties.
        rankings.clear()
        self.athlete('2', [dict(eventid='1', swimtime='00:01:00.00')])
        self.athlete('3', [dict(eventid='1', swimtime='00:01:01.00')])
        meet = Meet(self.write())
        rows = meet.sorted_results(list(meet.events.values()))
        self.assertEqual([r.place for r in rows], [1,1,3])
        self.assertTrue(meet.warnings)

    def test_configuration_names_and_sources(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        config = {'athletes':{'1':{'page':'Swimmer (nuotatore)','label':'Swimmer'}},
                  'source_url':'https://example.org/results.pdf'}
        report, pages = self.export(config)
        content = (self.output / pages[0]['filename']).read_text()
        self.assertIn('[[Swimmer (nuotatore)|Swimmer]]', content)
        self.assertIn('https://example.org/results.pdf', content)
        self.assertEqual(report['mapped_athlete_count'],1)
        self.assertNotIn('birthdate', (self.output / 'athlete_names.json').read_text())

    def test_local_previews_contain_exact_copyable_wikitext_and_index_links(self):
        self.event('1')
        self.event('2', number='2', distance='200')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        report, pages = self.export()
        index = (self.output / 'index.html').read_text()
        for page in pages:
            preview = (self.output / page['preview_filename']).read_text()
            contents = re.search(r"<textarea[^>]*>(.*?)</textarea>", preview, re.S).group(1)
            self.assertEqual(html.unescape(contents), (self.output / page['filename']).read_text())
            self.assertIn("href='" + page['preview_filename'] + "'", index)
            self.assertIn("href='" + page['filename'] + "' download", preview)
            self.assertIn("href='index.html'", preview)
            self.assertIn("id='wikitext' readonly", preview)
        self.assertEqual(report['page_count'], 2)

    def test_preview_escapes_markup_without_modifying_wiki_source(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        payload = '</textarea><script>alert(1)</script>'
        _, pages = self.export({'nations': {'ITA': payload}})
        page = pages[0]
        source = (self.output / page['filename']).read_text()
        preview = (self.output / page['preview_filename']).read_text()
        self.assertIn(payload, source)
        self.assertNotIn('<script>', preview)
        self.assertEqual(preview.count('</textarea>'), 1)
        contents = re.search(r"<textarea[^>]*>(.*?)</textarea>", preview, re.S).group(1)
        self.assertEqual(html.unescape(contents), source)

    def test_invalid_article_config_returns_clear_cli_errors(self):
        self.event('1')
        self.write()
        invalid = [({'competition_titel': 'Demo'}, 'Unknown config fields: competition_titel')]
        for field in ('competition_title', 'navigation_template', 'city', 'venue'):
            for value in (None, 42, [], {}):
                invalid.append(({field: value}, f'Config {field} must be a string'))
            invalid.append(({field: ' '}, f'Config {field} must not contain only whitespace'))
            invalid.append(({field: '[[Demo]]'}, f'Config {field} must be a plain title'))
        invalid += [
            ({'nations': []}, 'Config nations must be an object'),
            ({'nations': None}, 'Config nations must be an object'),
            ({'nations': {'ita': '{{ITA}}'}}, 'three-letter uppercase code'),
            ({'nations': {'ITALY': '{{ITA}}'}}, 'three-letter uppercase code'),
            ({'nations': {'ITA': None}}, "nations['ITA'] must be a nonempty wikitext string"),
            ({'nations': {'ITA': {}}}, "nations['ITA'] must be a nonempty wikitext string"),
            ({'nations': {'ITA': ' '}}, "nations['ITA'] must be a nonempty wikitext string"),
        ]
        config_path = self.folder / 'article.json'
        for config, message in invalid:
            with self.subTest(config=config):
                config_path.write_text(json.dumps(config))
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    result = main([str(self.path), '--config', str(config_path),
                                   '--output', str(self.output)])
                self.assertEqual(result, 1)
                self.assertIn(message, stderr.getvalue())
                self.assertNotIn('Traceback', stderr.getvalue())
                self.assertFalse(self.output.exists())

    def test_article_metadata_and_nation_wikitext_overrides_are_preserved(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        report, pages = self.export({'competition_title': 'Demo 2026',
                                    'navigation_template': '', 'city': '', 'venue': '',
                                    'nations': {'ITA': '{{ITA|nuoto}}'}})
        content = (self.output / pages[0]['filename']).read_text()
        self.assertIn('{{ITA|nuoto}}', content)
        self.assertIn('{{torna a|Demo 2026}}', content)
        self.assertNotIn('NuotoMondiali', content)
        self.assertEqual(report['competition_title'], 'Demo 2026')

    def test_invalid_athlete_mappings_return_clear_cli_errors_before_export(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        self.write()
        invalid = [
            ([], 'athletes must be an object'),
            (None, 'athletes must be an object'),
            ({'1': None}, "athletes['1']"),
            ({'1': 42}, "athletes['1']"),
            ({'1': ''}, 'nonempty page title'),
            ({'1': {'pag': 'Demo'}}, 'unknown fields: pag'),
            ({'1': {'page': None}}, '.page must be a string'),
            ({'1': {'label': []}}, '.label must be a string'),
            ({'1': {'label': ' '}}, '.label must not be blank'),
            ({'1': {'page': ' '}}, '.page must not be blank'),
            ({'1': '[[Demo]]'}, 'plain page title'),
            ({'1': {'page': 'Demo|Other'}}, 'plain page title'),
            ({'1': {'page': 'Demo\nOther'}}, 'plain page title'),
            ({'': 'Demo'}, 'nonempty athlete ID strings'),
        ]
        config_path = self.folder / 'config.json'
        for mappings, message in invalid:
            with self.subTest(mappings=mappings):
                config_path.write_text(json.dumps({'athletes': mappings}))
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    result = main([str(self.path), '--config', str(config_path),
                                   '--output', str(self.output)])
                self.assertEqual(result, 1)
                self.assertIn(message, stderr.getvalue())
                self.assertNotIn('Traceback', stderr.getvalue())
                self.assertFalse(self.output.exists())

    def test_name_only_mapping_and_deliberately_unlinked_label(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        self.athlete('2', [dict(eventid='1', swimtime='00:00:51.00', place='2')])
        _, pages = self.export({'athletes': {'1': 'Correct Name',
                                           '2': {'page': '', 'label': 'Unlinked Name'}}})
        content = (self.output / pages[0]['filename']).read_text()
        self.assertIn('[[Correct Name]]', content)
        self.assertIn('Unlinked Name', content)
        self.assertNotIn('[[Unlinked Name]]', content)

    def test_unused_athlete_mapping_warns_without_losing_results(self):
        self.event('1')
        self.athlete('1', [dict(eventid='1', swimtime='00:00:50.00', place='1')])
        report, pages = self.export({'athletes': {'999': 'Other Meet Swimmer'}})
        self.assertEqual(report['mapped_athlete_count'], 0)
        self.assertEqual(report['exported_result_count'], 1)
        self.assertIn("Configured athlete ID '999' is absent", report['warnings'][0])
        self.assertIn('Demo Swimmer1', (self.output / pages[0]['filename']).read_text())

    def test_bad_round_links_fail_before_output_and_nonempty_output_is_protected(self):
        event = self.event('1', previous='missing')
        with self.assertRaisesRegex(ValueError, 'previous-event'): self.export()
        self.assertFalse(self.output.exists())
        event.attrib.pop('preveventid')
        self.export()
        with self.assertRaisesRegex(ValueError, 'not empty'): self.export()

    def test_invalid_source_fails_without_partial_pages(self):
        self.event('1')
        with self.assertRaisesRegex(ValueError, 'source URL'):
            self.export({'source_url':'https://example.org/|bad'})
        self.assertFalse(self.output.exists())

    def test_bad_citation_configs_return_clear_cli_errors_before_export(self):
        self.event('1')
        self.write()
        good_source = {'url': 'https://example.org/results.pdf', 'title': 'Risultati finale'}
        title = '100 metri stile libero maschili'
        invalid = [
            ({'source_url': None}, 'Config source_url'),
            ({'source_url': 42}, 'Config source_url'),
            ({'source_url': ''}, 'Invalid source URL'),
            ({'source_url': 'https:///results.pdf'}, 'Invalid source URL'),
            ({'source_url': 'https://example.org:bad/results'}, 'Invalid source URL'),
            ({'source_url': 'https://example.org/\tresults'}, 'Invalid source URL'),
            ({'source_url': 'ftp://example.org/results'}, 'Invalid source URL'),
            ({'event_sources': []}, 'event_sources must be an object'),
            ({'event_sources': None}, 'event_sources must be an object'),
            ({'event_sources': {title: good_source}}, 'must be a list'),
            ({'event_sources': {title: [None]}}, 'must be an object'),
            ({'event_sources': {title: [{'title': 'Results'}]}}, '.url'),
            ({'event_sources': {title: [{'url': good_source['url']}]}}, '.title'),
            ({'event_sources': {title: [dict(good_source, title=' ')]}}, '.title'),
            ({'event_sources': {title: [dict(good_source, title=123)]}}, '.title'),
            ({'event_sources': {title: [dict(good_source, titel='typo')]}}, 'only url and title'),
            ({'event_sources': {'': [good_source]}}, 'nonempty short event titles'),
            # Unused citations are validated too, even with a global fallback.
            ({'source_url': good_source['url'],
              'event_sources': {'Typo event': [{'url': 'not-a-url', 'title': 'Results'}]}},
             "event_sources['Typo event'][0].url"),
        ]
        config_path = self.folder / 'citations.json'
        for config, message in invalid:
            with self.subTest(config=config):
                config_path.write_text(json.dumps(config))
                stderr = io.StringIO()
                with redirect_stderr(stderr):
                    result = main([str(self.path), '--config', str(config_path),
                                   '--output', str(self.output)])
                self.assertEqual(result, 1)
                self.assertIn(message, stderr.getvalue())
                self.assertNotIn('Traceback', stderr.getvalue())
                self.assertFalse(self.output.exists())

    def test_missing_citations_are_visible_in_index_and_manifest(self):
        self.event('1')
        self.event('2', number='2', distance='200')
        title = '100 metri stile libero maschili'
        config = {'event_sources': {title: [
            {'url': 'https://example.org/results.pdf?event=1&round=final',
             'title': 'Finale | Risultati'}]}}
        report, pages = self.export(config)
        self.assertEqual([p['source_count'] for p in pages], [1, 0])
        self.assertEqual(report['pages_without_configured_sources'], [pages[1]['title']])
        index = (self.output / 'index.html').read_text()
        self.assertIn('Pagine senza fonti: 1', index)
        self.assertEqual(index.count('Fonte da aggiungere'), 1)
        self.assertIn('Fonti da verificare: 1', index)
        content = (self.output / pages[0]['filename']).read_text()
        self.assertIn('https://example.org/results.pdf?event=1&round=final', content)
        self.assertIn('Finale &#124; Risultati', content)

    def test_global_and_event_citations_are_both_retained(self):
        self.event('1')
        self.event('2', number='2', distance='200')
        config = {'source_url': 'https://example.org/meet', 'event_sources': {
            '100 metri stile libero maschili': [
                {'url': 'https://example.org/final.pdf', 'title': 'Finale'}],
            'Another meet event': [],
        }}
        report, pages = self.export(config)
        self.assertEqual([p['source_count'] for p in pages], [2, 1])
        self.assertEqual(report['pages_without_configured_sources'], [])
        self.assertIn("source event title 'Another meet event' is absent", report['warnings'][0])
        content = (self.output / pages[0]['filename']).read_text()
        self.assertIn('https://example.org/meet', content)
        self.assertIn('https://example.org/final.pdf', content)
        self.assertEqual(len(config['event_sources']['100 metri stile libero maschili']), 1)

    def test_all_events_are_exported_and_cli_accepts_paths(self):
        self.event('1')
        self.event('2', number='2', distance='200')
        self.write()
        self.assertEqual(main([str(self.path), '--output', str(self.output)]), 0)
        manifest = json.loads((self.output / 'manifest.json').read_text())
        self.assertEqual(len(manifest),2)
        self.assertEqual(len(list(self.output.glob('*.wiki'))),2)


if __name__ == '__main__': unittest.main()
