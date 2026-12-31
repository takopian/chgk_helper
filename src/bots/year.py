"""Private, one-message walkthrough of the player's year."""
import os
import re
from collections import defaultdict
from datetime import datetime
from fractions import Fraction
from html import escape

from pytz import timezone
from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import BadRequest

from db.session import async_session
from db.year import load_year
from year_review import nominations, others, partners, percent, preferences, share, summarize


MONTHS = 'Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь'.split()
STEPS = ('start', 'form', 'rare', 'friends', 'likes', 'sources', 'prizes', 'critics', 'all', 'favorites')
PREVIEW = os.getenv('YEAR_REVIEW_PREVIEW', '1') != '0'
ADMIN = int(os.getenv('PERMITTED_ADMIN_TG_ID', '0'))


def can_view(update):
    chat, user = update.effective_chat, update.effective_user
    return (chat is not None and chat.type == 'private' and user is not None and chat.id == user.id
            and (not PREVIEW or user.id == ADMIN))


def safe(text, limit=64):
    value = ' '.join(text.split())
    return escape(value if len(value) <= limit else value[:limit - 1] + '…', quote=False)


def rate(n, total):
    return f'{n} из {total} ({percent(share(n, total))})' if total else 'пока нет данных'


def question_card(q):
    return (f'<b>Вопрос от {q.day:%d.%m.%Y}</b>\n{safe(q.competition)}\n\n'
            f'{safe(q.body, 1700)}\n\nОтвет под спойлером\n'
            f'<tg-spoiler>{safe(q.solution.split("Комментарий:")[0], 500)}</tg-spoiler>')


def sources(rounds, me, attr, labels):
    lines = []
    for label, choice in zip(labels, preferences(rounds, me, attr)):
        if not choice:
            lines.append(f'{label} — пока не определён')
            continue
        names, (ratio, n) = choice
        more = f' и ещё {len(names) - 1}' if len(names) > 1 else ''
        lines.append(f'{label}\n<b>{safe(names[0], 100)}{more}</b> · {int(ratio * n)} из {n}')
    return '\n\n'.join(lines)


def friends(rounds, me, stats, names):
    twin, twins, brother, matches, rival = partners(rounds, me, stats)
    lines = []
    if twin is not None:
        fraction, n = twins[twin]
        lines.append(f'🧬 <b>Интеллектуальный близнец — {names[twin]}</b>\n'
                     f'На {int(fraction * n)} из {n} общих вопросов вы оба ответили верно или оба ошиблись.')
    if brother is not None:
        lines.append(f'🛸 <b>Брат по разуму — {names[brother]}</b>\n'
                     f'Одинаковых неверных версий — {matches[brother]}.')
    if rival is not None:
        lines.append(f'⚔️ <b>Заклятый соперник — {names[rival]}</b>\n'
                     f'У вас самая близкая точность. У тебя {percent(stats[me].accuracy)}, '
                     f'у соперника {percent(stats[rival].accuracy)}.')
    if not lines:
        lines.append('Пока совпадений мало. Загляни сюда после следующих вопросов.')
    return '\n\n'.join(lines)


def awards_text(awards, names):
    lines = []
    for award in awards:
        if not award.winners:
            continue
        who = ', '.join(names[uid] for uid in award.winners[:3])
        if len(award.winners) > 3:
            who += f' и ещё {len(award.winners) - 3}'
        lines.append(f'<b>{award.title}</b>\n{who} · {award.score}\n<i>{award.rule}</i>')
    return '\n\n'.join(lines) or 'Пока недостаточно данных для наград.'


def build_pages(me, players, rounds):
    stats = {uid: summarize(rounds, uid) for uid in players}
    p = stats[me]
    names = {uid: safe(name, 32) for uid, name in players.items()}
    ranked = sorted(players, key=lambda uid: (-stats[uid].correct, names[uid]))
    ranks = {}
    for i, uid in enumerate(ranked, 1):
        ranks.setdefault(stats[uid].correct, i)
    awards = nominations(stats)
    confirmed = [q for q in rounds if q.confirmed]
    pages = {}

    def add(key, title, content, *links):
        pages[key] = (title, content, links)

    add('start', '🎯 Твой год в ЧГК',
        f'Всего ответов — <b>{p.answered}</b>\n'
        f'Взято среди проверенных — <b>{rate(p.correct, p.graded)}</b>\n'
        f'Без оценки — {p.answered - p.graded}\n\n'
        f'🏆 Место по числу взятий — <b>{ranks[p.correct]} из {len(players)}</b>\n\n'
        'Сколько раз ты спас вопрос от гроба? И кто твой интеллектуальный близнец?',
        ('🏆 Рейтинг года', 'rank0'))
    for i in range(0, len(ranked), 10):
        links = [('К результатам', 'start')]
        if i:
            links.append(('← Выше', f'rank{i-10}'))
        if i + 10 < len(ranked):
            links.append(('Ниже →', f'rank{i+10}'))
        lines = []
        for uid in ranked[i:i+10]:
            score = stats[uid].correct
            line = f'{ranks[score]}. {names[uid]} — {score}'
            lines.append(f'<b>{line} ← ты</b>' if uid == me else line)
        add(f'rank{i}', '🏆 Взято за год', '\n'.join(lines), *links)

    best = p.best_month
    form = f'🔥 Лучшая серия взятий подряд — <b>{p.streak}</b>\n\n'
    if best:
        scores = p.months[best]
        form += (f'Лучший месяц — <b>{MONTHS[best-1].lower()}</b>. Взято {rate(sum(scores), len(scores))}.'
                 '\n\n<i>Сравниваем точность за месяцы с пятью и более проверенными ответами.</i>')
    else:
        form += 'Для выбора лучшего месяца нужно хотя бы пять проверенных ответов за месяц.'
    add('form', '📈 На пике формы', form, ('📅 По месяцам', 'months'))
    add('months', '📅 Взято среди проверенных',
        '\n'.join(f'{MONTHS[m-1]} — {rate(sum(v), len(v))}' for m, v in sorted(p.months.items()))
        or 'Проверенных ответов пока нет.', ('Назад', 'form'))

    rare = (f'⚰️ Кол-во спасений от гроба — <b>{p.rescues}</b>\n'
            'Спасение засчитывается, когда только ты даёшь правильный ответ.')
    hits = [q for q in confirmed if q.results.get(me)]
    links = []
    if hits:
        q = min(hits, key=lambda q: (Fraction(q.taken, len(q.results)), -len(q.results)))
        rare += (f'\n\n💎 Самое ценное взятие — {q.day:%d.%m}. '
                 f'Справились {q.taken} из {len(q.results)} игроков.')
        add('hit', '💎 Самое ценное взятие', question_card(q), ('Назад', 'rare'))
        links.append(('Вспомнить вопрос', 'hit'))
    add('rare', '🏺 Спасения от гроба', rare + '\n\n<i>От 5 игроков, все ответы проверены.</i>', *links)
    add('friends', '🤝 С кем ты на одной волне', friends(rounds, me, stats, names))

    tastes = (f'👍 Лайков — {rate(p.likes, p.ratings)}\n'
              f'❤️ Лайков после промаха — {rate(p.liked_misses, p.missed_rated)}\n'
              f'👎 Дизлайков после взятия — {rate(p.disliked_hits, p.rated_hits)}\n\n'
              f'Согласие с большинством остальных — {rate(p.agreed, p.compared)}.'
              if p.ratings else 'В этом году ты ещё не оценивал вопросы.')
    unpopular = [q for q in rounds if q.votes.get(me) and me in q.results
                 and len(q.votes) >= 3 and 2 * (sum(q.votes.values()) - 1) < len(q.votes) - 1]
    links = []
    if unpopular:
        q = min(unpopular, key=lambda q: (Fraction(*others(q, me)), -len(q.votes)))
        up, n = others(q, me)
        tastes += f'\n\nА вот {q.day:%d.%m} ты поставил лайк, хотя {n-up} из {n} остальных поставили дизлайк.'
        add('odd', '🦄 Твой самый спорный лайк', question_card(q), ('Назад', 'likes'))
        links.append(('Что за вопрос?', 'odd'))
    add('likes', '💬 Как ты оценивал вопросы', tastes, *links)
    authors = sources(rounds, me, 'authors', ('👍 Любимый автор', '👎 Нелюбимый автор'))
    tournaments = sources(rounds, me, 'tournaments', ('👍 Любимый турнир', '👎 Нелюбимый турнир'))
    add('sources', '✍️ Авторы и турниры', f'{authors}\n\n{tournaments}\n\n'
        '<i>Сравниваем доли лайков и дизлайков по вопросам с известным источником. '
        'Нужно хотя бы две оценки и больше половины голосов за один вариант.</i>')

    mine = [award.title for award in awards if me in award.winners]
    intro = 'Твои награды\n' + '\n'.join(mine) + '\n\n' if mine else ''
    add('prizes', '🏆 Номинации года', intro + awards_text(awards[:4], names))
    add('critics', '🎭 Награды за вкусы', awards_text(awards[4:], names) +
        '\n\n<i>Для каждой номинации берём от 10 оценок в её категории.</i>')

    total = sum(v.answered for v in stats.values())
    graded = sum(v.graded for v in stats.values())
    correct = sum(v.correct for v in stats.values())
    add('all', '🌍 Как сыграли все',
        f'Игроков — {len(players)}\nТурниров бота — {len({q.competition_id for q in rounds})}\n'
        f'Вопросов — {len(rounds)}\nОтветов без дублей — {total}\n'
        f'Взято среди проверенных — {rate(correct, graded)}\nБез оценки — {total-graded}\n\n'
        f'Из {len(confirmed)} вопросов с полной проверкой и хотя бы пятью игроками\n'
        f'⚰️ Никто не взял — {sum(q.taken == 0 for q in confirmed)}\n'
        f'🏺 Спасли от гроба — {sum(q.taken == 1 for q in confirmed)}\n'
        f'🎉 Взяли все — {sum(q.taken == len(q.results) for q in confirmed)}')

    lines = []
    rated = [q for q in rounds if q.votes]
    for vote, label in [(True, '👍 Больше всего лайков'), (False, '👎 Больше всего дизлайков')]:
        if any(vote in q.votes.values() for q in rated):
            q = max(rated, key=lambda q: list(q.votes.values()).count(vote))
            lines.append(f'{label} — {list(q.votes.values()).count(vote)}\n'
                         f'{q.day:%d.%m} · {safe(q.body, 135) if me in q.results else safe(q.competition)}')
    competitions = {q.competition_id: q.competition for q in rounds}
    by_comp = defaultdict(list)
    for q in rounds:
        by_comp[q.competition_id].extend(v for v in q.results.values() if v is not None)
    comps = [c for c, v in by_comp.items() if len(v) >= 10]
    if comps:
        hardest = min(comps, key=lambda c: Fraction(sum(by_comp[c]), len(by_comp[c])))
        scores = by_comp[hardest]
        lines.append(f'🧩 Самый сложный турнир бота — <b>{safe(competitions[hardest])}</b>\n'
                     f'Взято {rate(sum(scores), len(scores))} среди проверенных ответов.')
    add('favorites', '🎬 Чем запомнился год', '\n\n'.join(lines) or 'До встречи в следующей игре!')
    return pages


def render_page(year, pages, key):
    def button(label, target):
        return InlineKeyboardButton(label, callback_data=f'year:{year}:{target}')

    if key == 'menu':
        rows = [[button(pages[k][0], k)] for k in STEPS]
        return f'<b>Итоги {year} года</b>\nКуда заглянем?', InlineKeyboardMarkup(rows)
    if key not in pages:
        key = 'start'
    title, content, links = pages[key]
    rows = [[button(label, target) for label, target in links]] if links else []
    caption = str(year)
    if key in STEPS:
        i = STEPS.index(key)
        caption += f'   ·   {i + 1} / {len(STEPS)}'
        nav = []
        if i:
            nav.append(button('‹ Назад', STEPS[i-1]))
        nav.append(button('Разделы', 'menu'))
        if i + 1 < len(STEPS):
            nav.append(button('Дальше ›', STEPS[i+1]))
        else:
            nav.append(button('Сначала ↺', 'start'))
        rows.append(nav)
    return f'<i>{caption}</i>\n<b>{title}</b>\n\n{content}', InlineKeyboardMarkup(rows)


def today_msk():
    return datetime.now(timezone('Europe/Moscow')).date()


async def show_year(update, context, year, key):
    # Keep only rendered pages for this private chat, never the other players' answers.
    # A new command refreshes scores. Old buttons also work after a bot restart.
    query = update.callback_query
    today = today_msk()
    cached = context.user_data.get('year_review')
    if query and cached and cached[:2] == (year, today):
        pages = cached[2]
    else:
        async with async_session() as session:
            data = await load_year(session, year, today, update.effective_user.id)
        pages = build_pages(*data) if data else None
        context.user_data['year_review'] = (year, today, pages)

    if pages:
        text, markup = render_page(year, pages, key)
    else:
        text = f'За {year} год у тебя пока нет ответов.'
        if year == today.year:
            text += f'\nИтоги прошлого года — /year {year-1}.'
        markup = None
    options = dict(text=text, parse_mode='HTML', reply_markup=markup, disable_web_page_preview=True)
    if query:
        try:
            await query.edit_message_text(**options)
        except BadRequest as exc:
            if 'message is not modified' not in str(exc).lower():
                raise
    else:
        await update.message.reply_text(**options)


async def year_command(update, context):
    if not can_view(update):
        return
    current = today_msk().year
    args = context.args or []
    if args and (len(args) != 1 or not re.fullmatch(r'[1-9][0-9]{3}', args[0]) or int(args[0]) > current):
        await update.message.reply_text(f'Попробуй /year или укажи год, например /year {current-1}.')
        return
    await show_year(update, context, int(args[0]) if args else current, 'start')


async def year_callback(update, context):
    query = update.callback_query
    match = re.fullmatch(r'year:([1-9][0-9]{3}):([a-z0-9]+)', query.data)
    if not match or not can_view(update) or int(match[1]) > today_msk().year:
        await query.answer()
        return
    await query.answer()
    await show_year(update, context, int(match[1]), match[2])
