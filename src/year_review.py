"""Statistics for /year. A missing verdict never counts as a wrong answer."""
from collections import defaultdict
from dataclasses import dataclass, field
from fractions import Fraction

from db.year import Round


def share(n, total):
    return Fraction(n, total) if total else None


def percent(value):
    return '—' if value is None else f'{float(value):.1%}'.replace('.', ',')


def others(q, uid):
    votes = [v for k, v in q.votes.items() if k != uid]
    return sum(votes), len(votes)


@dataclass
class Player:
    answered: int = 0
    graded: int = 0
    correct: int = 0
    streak: int = 0
    rescues: int = 0
    hard: int = 0
    likes: int = 0
    ratings: int = 0
    missed_rated: int = 0
    liked_misses: int = 0
    rated_hits: int = 0
    disliked_hits: int = 0
    agreed: int = 0
    compared: int = 0
    months: dict[int, list[bool]] = field(default_factory=lambda: defaultdict(list))

    @property
    def accuracy(self):
        return share(self.correct, self.graded)

    @property
    def best_month(self):
        months = [m for m, scores in self.months.items() if len(scores) >= 5]
        return max(months, key=lambda m: (Fraction(sum(self.months[m]), len(self.months[m])),
                                          len(self.months[m])), default=None)


def summarize(rounds: list[Round], uid: int) -> Player:
    p = Player()
    run = 0
    for q in rounds:
        v = q.results.get(uid)
        p.answered += uid in q.results
        if v is not None:
            p.graded += 1
            p.correct += v
            p.months[q.day.month].append(v)
        run = run + 1 if v else 0
        p.streak = max(run, p.streak)
        if v and q.confirmed:
            p.rescues += q.taken == 1
            p.hard += 5 * q.taken <= len(q.results)

        if uid not in q.votes:
            continue
        like = q.votes[uid]
        p.ratings += 1
        p.likes += like
        if v is False:
            p.missed_rated += 1
            p.liked_misses += like
        if v is True:
            p.rated_hits += 1
            p.disliked_hits += not like
        up, n = others(q, uid)
        if n >= 2 and 2 * up != n:
            p.compared += 1
            p.agreed += like == (2 * up > n)
    return p


def partners(rounds, me, stats):
    twins, brothers, rivals = {}, {}, {}
    for uid, player in stats.items():
        if uid == me:
            continue
        common = [q for q in rounds if q.results.get(me) is not None and q.results.get(uid) is not None]
        if len(common) >= 10:
            same = sum(q.results[me] == q.results[uid] for q in common)
            twins[uid] = (Fraction(same, len(common)), len(common))
        matches = sum(me in q.wrong and q.wrong[me] == q.wrong.get(uid) for q in common)
        if matches:
            brothers[uid] = matches
        if min(stats[me].graded, player.graded) >= 10:
            rivals[uid] = (abs(stats[me].accuracy - player.accuracy), -len(common))
    return (max(twins, key=twins.get, default=None), twins,
            max(brothers, key=brothers.get, default=None), brothers,
            min(rivals, key=rivals.get, default=None))


def preferences(rounds, uid, attr):
    votes = defaultdict(list)
    for q in rounds:
        if uid in q.votes:
            for name in getattr(q, attr):
                votes[name].append(q.votes[uid])

    def pick(liked):
        candidates = {}
        for name, ratings in votes.items():
            n = len(ratings)
            count = ratings.count(liked)
            if n >= 2 and count * 2 > n:
                candidates[name] = (Fraction(count, n), n)
        if not candidates:
            return None
        best = max(candidates.values())
        return sorted(k for k, v in candidates.items() if v == best), best

    return pick(True), pick(False)


@dataclass
class Award:
    title: str
    rule: str
    winners: list[int]
    score: str


def nominations(stats):
    awards = []

    def award(title, rule, metric):
        values = {uid: value for uid, p in stats.items() if (value := metric(p))}
        best = max(values.values(), default=None)
        winners = [uid for uid, score in values.items() if score == best]
        score = percent(best) if isinstance(best, Fraction) else str(best or '')
        awards.append(Award(title, rule, winners, score))

    award('🏺 Расхититель гробниц', 'Больше всех спасений от гроба', lambda p: p.rescues)
    award('🧀 Самый вонючий чгкшник', 'Лучшая точность от 10 проверенных ответов',
          lambda p: p.accuracy if p.graded >= 10 else None)
    award('🪨 Сизиф года', 'Больше всего вопросов с ответом за год', lambda p: p.answered)
    award('🧨 Убийца гробов', 'Больше всего взятий на вопросах, с которыми справились не более 20% игроков',
          lambda p: p.hard)
    award('😇 Добряк', 'Самая высокая доля лайков', lambda p: share(p.likes, p.ratings) if p.ratings >= 10 else None)
    award('😈 Душнила', 'Самая высокая доля дизлайков',
          lambda p: share(p.ratings - p.likes, p.ratings) if p.ratings >= 10 else None)
    award('🫡 Благородный знаток', 'Чаще всех лайкает вопросы, которые не взял',
          lambda p: share(p.liked_misses, p.missed_rated) if p.missed_rated >= 10 else None)
    award('🧂 Солевой магнат', 'Чаще всех ставит дизлайк после промаха',
          lambda p: share(p.missed_rated - p.liked_misses, p.missed_rated) if p.missed_rated >= 10 else None)
    award('🦄 Нетакуся', 'Чаще всех расходится с большинством в оценках',
          lambda p: share(p.compared - p.agreed, p.compared) if p.compared >= 10 else None)
    return awards
