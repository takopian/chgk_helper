import sys
import unittest
from datetime import date
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from bots import year
from db.year import Round, load_year
from year_review import summarize, partners, preferences, nominations


def game(day=1, **kwargs):
    return Round(date(2026, 1, day), 'Турнир & К', 'Вопрос <один>', 'Ответ', 10, **kwargs)


class Scores(unittest.TestCase):
    def test_only_confirmed_rescues(self):
        solo = game(results={1: True, 2: False, 3: False, 4: False, 5: False})
        pending = game(results={**solo.results, 6: None})
        small = game(results={1: True, 2: False})
        shared = game(results={**solo.results, 6: True})
        rounds = [solo, pending, game(), small, shared, game(results={1: None})]
        p = summarize(rounds, 1)
        self.assertEqual((p.rescues, p.streak), (1, 2))
        self.assertEqual((p.answered, p.graded, p.correct), (5, 4, 4))
        self.assertIsNone(p.best_month)
        self.assertEqual(summarize([solo] * 5, 1).best_month, 1)

    def test_preferences_and_majority_exclude_self(self):
        liked = game(results={1: False}, votes={1: True, 2: False, 3: False},
                     authors=['Анна', 'Иван'], tournaments=['Кубок'])
        disliked = game(results={1: True}, votes={1: False, 2: True, 3: False},
                        authors=['Борис', 'Иван'], tournaments=['Первенство'])
        rounds = [liked, disliked] * 2
        p = summarize(rounds, 1)
        self.assertEqual((p.agreed, p.compared, p.liked_misses, p.disliked_hits), (0, 2, 2, 2))
        self.assertEqual(preferences(rounds, 1, 'authors'), ((['Анна'], (1, 2)), (['Борис'], (1, 2))))
        self.assertEqual(preferences(rounds, 1, 'tournaments'), ((['Кубок'], (1, 2)), (['Первенство'], (1, 2))))
        self.assertEqual(preferences([liked], 1, 'authors'), (None, None))

    def test_rescues_browse_both_ways_and_jump_to_highlight(self):
        solo = {1: True, 2: False, 3: False, 4: False, 5: False}
        games = [game(1, results=solo), game(2, results={**solo, 6: None}),
                 game(3, results={**solo, 6: False}), game(4, results={**solo, 2: True}),
                 game(5, results={**solo, 1: False, 2: True}), game(6, results=solo)]
        pages = year.build_pages(1, {1: 'Я', 2: 'Друг'}, games)

        def targets(key):
            return [target for _, target in pages[key][2]]

        self.assertEqual(targets('rare'), ['rescue0', 'hit'])
        self.assertEqual(targets('rescue0'), ['rare', 'hit'])
        self.assertEqual(targets('hit'), ['rescue0', 'rare', 'rescue2'])
        self.assertEqual(targets('rescue2'), ['hit', 'rare'])
        for i, (key, day) in enumerate([('rescue0', 1), ('hit', 3), ('rescue2', 6)], 1):
            text, markup = year.render_page(2026, pages, key)
            self.assertIn(f'Спасение {i} из 3', text)
            self.assertIn(f'0{day}.01.2026', text)
            self.assertIn('<tg-spoiler>', text)
            self.assertTrue(any(b.callback_data == 'year:2026:rare' for b in markup.inline_keyboard[0]))

    def test_rescue_single_and_unrelated_highlight(self):
        solo = game(results={i: i == 1 for i in range(1, 6)})
        shared = game(2, results={i: i <= 2 for i in range(1, 13)})
        for rounds, targets in [([solo], ['hit']), ([shared], ['hit']), ([solo, shared], ['rescue0', 'hit'])]:
            pages = year.build_pages(1, {1: 'Я'}, rounds)
            self.assertEqual([key for _, key in pages['rare'][2]], targets)
            for key in targets:
                self.assertEqual([target for _, target in pages[key][2]], ['rare'])

    def test_partners_and_awards(self):
        group = [game(results={1: True, 2: True, 3: False, 4: None}),
                 game(results={1: False, 2: False, 3: True, 4: None}, wrong={1: 'пушкин', 2: 'пушкин'})] * 6
        group.append(game(results={3: True, 4: True}))
        stats = {uid: summarize(group, uid) for uid in range(1, 5)}
        twin, pairs, brother, matches, rival = partners(group, 1, stats)
        self.assertEqual((twin, pairs[twin], brother, matches[brother], rival), (2, (1, 12), 2, 6, 2))
        awards = nominations(stats)
        self.assertEqual(awards[1].winners, [3])
        self.assertEqual(awards[2].winners, [3, 4])
        self.assertIn('Рабочий класс', awards[2].title)
        self.assertEqual(awards[2].label, 'Больше всего ответов на вопросы')
        self.assertFalse(awards[0].winners)
        self.assertEqual(stats[3].accuracy, Fraction(7, 13))

    def test_awards_for_feedback(self):
        games = [game(results={1: False, 2: False}, votes={1: True, 2: False, 3: False, 4: False})] * 10
        awards = nominations({u: summarize(games, u) for u in (1, 2)})
        self.assertEqual([a.winners for a in awards[3:]], [[1], [2], [1], [2], [1]])

    def test_accuracy_shows_actual_counts_without_eligibility_notes(self):
        games = [game(results={1: True})] * 67 + [game(results={1: False})] * 45
        games.append(game(results={1: None, 2: True}))
        pages = year.build_pages(1, {1: 'А', 2: 'Б'}, games)
        self.assertIn('А · Точность — 59,8% (67 из 112)', pages['prizes'][1])
        self.assertNotIn('от 10', pages['prizes'][1])
        self.assertNotIn('Убийца гробов', pages['prizes'][1])
        self.assertIn('Добряк', year.build_pages(1, {1: 'А'}, [game(votes={1: True})]*10)['critics'][1])

    def test_pages_escaped_and_navigable(self):
        players = {u: '<мне&>' for u in range(1, 25)}
        group = [game(results={u: u == 1 for u in players}, votes={1: True, 2: False, 3: False})] * 12
        pages = year.build_pages(1, players, group)
        self.assertTrue({'rank20', 'odd', 'hit'}.issubset(pages))
        self.assertIn('Вопрос &lt;один&gt;', pages['hit'][1])
        self.assertIn('Расхититель гробниц', pages['prizes'][1])
        keys = set(pages) | {'menu'}
        seen, queue = set(), ['start']
        while queue:
            k = queue.pop()
            if k in seen:
                continue
            seen.add(k)
            text, markup = year.render_page(2026, pages, k)
            self.assertNotIn('<мне&>', text)
            self.assertLess(len(text.encode('utf-16-le')), 8192)
            for row in markup.inline_keyboard:
                for btn in row:
                    self.assertLessEqual(len(btn.callback_data.encode()), 64)
                    queue.append(btn.callback_data.split(':')[-1])
        self.assertEqual(seen, keys)

    def test_no_grades_and_no_feedback(self):
        pages = year.build_pages(1, {1: 'Я'}, [game(results={1: None})])
        self.assertIn('Без оценки — 1', pages['start'][1])
        self.assertNotIn('Без оценки', pages['all'][1])
        self.assertNotIn('hit', pages)
        self.assertNotIn('odd', pages)
        self.assertNotIn('0,0%', pages['start'][1])

    def test_tied_sources_expand_and_return_to_same_step(self):
        authors = [f'Автор {i}' for i in range(5)]
        tours = [f'Кубок {i:02d}' for i in range(14)]
        games = [game(votes={1: False}, authors=authors, tournaments=tours)] * 2
        games += [game(votes={1: True}, authors=['А & Б'])] * 4
        pages = year.build_pages(1, {1: 'Я'}, games)

        def view(key):
            text, markup = year.render_page(2026, pages, key)
            targets = {b.text: b.callback_data.split(':')[-1] for row in markup.inline_keyboard for b in row}
            return text, targets

        overview, buttons = view('sources')
        self.assertIn('А &amp; Б', overview)
        self.assertIn('Лайки — 4 из 4', overview)
        self.assertIn('Дизлайки — 2 из 2 у каждого', overview)
        self.assertNotIn('и ещё', overview)
        details, back = view(buttons['👎 Авторы (5) ▾'])
        for author in authors:
            self.assertIn(author, details)
        self.assertEqual(back['Свернуть ▴'], 'sources')
        first = buttons['👎 Турниры (14) ▾']
        one, nav1 = view(first)
        two, nav2 = view(nav1['→'])
        three, nav3 = view(nav2['→'])
        self.assertEqual(nav2['←'], first)
        self.assertNotIn('→', nav3)
        self.assertEqual(nav3['Свернуть ▴'], 'sources')
        for tournament in tours:
            self.assertEqual((one + two + three).count(tournament), 1)

    def test_no_methodology_notes_or_hidden_winners(self):
        players = {u: f'Игрок {u}' for u in range(5)}
        games = [game(results={uid: True for uid in players})] * 10
        pages = year.build_pages(0, players, games)
        for title, body, links in pages.values():
            self.assertNotIn('и ещё', body)
            self.assertNotIn('<i>', body)
            self.assertNotIn('хотя бы', body)
        for label, target in pages['prizes'][2]:
            self.assertIn('(5)', label)
            for name in players.values():
                self.assertIn(name, pages[target][1])
            self.assertIn(('Свернуть ▴', 'prizes'), pages[target][2])
        self.assertEqual(len(pages['prizes'][2]), 2)

    def test_shared_rank_and_no_spoilers(self):
        q = game(results={2: True, 3: True}, votes={2: True})
        pages = year.build_pages(1, {1: 'A', 2: 'B', 3: 'C'}, [q, game(results={1: False})])
        self.assertIn('3 из 3', pages['start'][1])
        self.assertEqual(pages['rank0'][1].count('1. '), 2)
        self.assertNotIn('Вопрос &lt;один&gt;', pages['favorites'][1])
        self.assertNotIn('Ответ', pages['liked'][1])
        self.assertNotIn('disliked', pages)

    def test_last_step_questions_open_and_return(self):
        up = game(1, results={1: True}, votes={1: True, 2: True})
        down = game(2, results={2: False}, votes={2: False})
        down.body = 'Другой вопрос'
        pages = year.build_pages(1, {1: 'А', 2: 'Б'}, [up, down])
        last, buttons = year.render_page(2026, pages, year.STEPS[-1])
        self.assertIn('10 / 10', last)
        self.assertEqual(len(buttons.inline_keyboard[0]), 2)
        for button, q in zip(buttons.inline_keyboard[0], [up, down]):
            key = button.callback_data.split(':')[-1]
            detail, nav = year.render_page(2026, pages, key)
            self.assertIn(year.safe(q.body), detail)
            self.assertEqual('<tg-spoiler>' in detail, 1 in q.results)
            back = nav.inline_keyboard[0][0]
            self.assertEqual(back.callback_data, 'year:2026:favorites')
            self.assertEqual(year.render_page(2026, pages, back.callback_data.split(':')[-1])[0], last)


class YearHandler(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ctx = SimpleNamespace(args=['2026'], user_data={'submit_step': 'await_answer'})
        self.update = SimpleNamespace(message=AsyncMock(), callback_query=None,
                                      effective_chat=SimpleNamespace(type='private', id=12),
                                      effective_user=SimpleNamespace(id=12))
        clock = patch.object(year, 'today_msk', return_value=date(2026, 12, 31))
        clock.start()
        self.addCleanup(clock.stop)

    async def test_any_private_user_can_open_own_review_and_navigate(self):
        self.update.effective_user.id = self.update.effective_chat.id = 15
        self.ctx.args = []
        with patch.object(year, 'load_year', return_value=(1, {1: 'Я'}, [game(results={1: True})])) as load:
            await year.year_command(self.update, self.ctx)
            self.assertEqual(load.await_args.args[1:], (2026, date(2026, 12, 31), 15))
            self.update.message.reply_text.assert_awaited_once()
            self.update.callback_query = AsyncMock(data='year:2026:menu')
            await year.year_callback(self.update, self.ctx)
            self.update.callback_query.edit_message_text.assert_awaited_once()

    async def test_new_year_without_answers_links_to_previous_year(self):
        self.ctx.args = []
        with patch.object(year, 'today_msk', return_value=date(2027, 1, 1)), \
                patch.object(year, 'load_year', return_value=None):
            await year.year_command(self.update, self.ctx)
            reply = self.update.message.reply_text.await_args.kwargs
            self.assertIn('2027', reply['text'])
            self.assertEqual(reply['reply_markup'].inline_keyboard[0][0].callback_data, 'year:2026:start')

    async def test_private_and_year_validation(self):
        with patch.object(year, 'load_year') as load:
            for args in (['abc'], ['2027'], ['2026', '123']):
                self.ctx.args = args
                await year.year_command(self.update, self.ctx)
            self.update.effective_chat.type = 'group'
            self.ctx.args = []
            await year.year_command(self.update, self.ctx)
            load.assert_not_awaited()

    async def test_page_change_uses_private_snapshot_and_preserves_answer_step(self):
        with patch.object(year, 'load_year', return_value=(1, {1: 'Я'}, [game(results={1: True})])) as load:
            await year.year_command(self.update, self.ctx)
            query = self.update.callback_query = AsyncMock(data='year:2026:rare', from_user=self.update.effective_user)
            await year.year_callback(self.update, self.ctx)
            query.answer.assert_awaited_once()
            self.assertIn('Спасения от гроба', query.edit_message_text.await_args.kwargs['text'])
            self.assertEqual(load.await_count, 1)
            self.assertEqual(self.ctx.user_data['submit_step'], 'await_answer')
            self.ctx.user_data.clear()
            await year.year_callback(self.update, self.ctx)
            self.assertEqual(load.await_count, 2)
            self.update.effective_chat.id = 1
            await year.year_callback(self.update, self.ctx)
            self.assertEqual(query.edit_message_text.await_count, 2)

    async def test_loader_prefers_graded_and_normalizes_wrong_versions(self):
        session = AsyncMock()
        session.scalar.return_value = 1
        data = MagicMock()
        data.all.return_value = [(1, 1, 'Ира', False, 'ЁЖ!'), (1, 1, 'Ира', None, 'нет')]
        session.execute.side_effect = [data, [(1, date(2026, 1, 1), 'Т', 'Q', 'A', 10)],
                                       [(1, 1, True)], [(1, 'Оля')], [(1, 'Кубок')]]
        me, names, rounds = await load_year(session, 2026, date(2026, 12, 31), 12)
        self.assertEqual(rounds[0].wrong, {1: 'еж'})
        self.assertEqual(rounds[0].results, {1: False})
        self.assertEqual(rounds[0].authors, ['Оля'])
        self.assertEqual(rounds[0].tournaments, ['Кубок'])
