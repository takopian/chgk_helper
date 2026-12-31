"""Annual snapshots use the question date. Answer submission dates are unavailable."""
from dataclasses import dataclass, field
from datetime import date

from sqlalchemy import func, select

from db.models import (Answer, Author, Competition, Question, QuestionFeedback, QuestionPool,
                       Tournament, User, question_authors, question_tournaments)


@dataclass
class Round:
    day: date
    competition: str
    body: str
    solution: str
    competition_id: int
    results: dict[int, bool | None] = field(default_factory=dict)
    wrong: dict[int, str] = field(default_factory=dict)
    votes: dict[int, bool] = field(default_factory=dict)
    authors: list[str] = field(default_factory=list)
    tournaments: list[str] = field(default_factory=list)

    @property
    def taken(self):
        return sum(v is True for v in self.results.values())

    @property
    def confirmed(self):
        return len(self.results) >= 5 and None not in self.results.values()


async def load_year(session, year: int, today: date, telegram_id: int):
    period = Question.date.between(date(year, 1, 1), min(date(year, 12, 31), today))
    me = await session.scalar(select(User.id).where(User.tg_id == telegram_id))
    if me is None:
        return None

    # An old practice submission can duplicate a graded answer. Keep one verdict per pair.
    answers = (await session.execute(
        select(Answer.question_id, User.id, User.username, Answer.is_correct, Answer.answer)
        .select_from(Answer).join(User).join(Question).where(period)
        .order_by(Answer.is_correct.is_(None), Answer.id)
    )).all()
    players = {uid: name.strip() or 'Игрок без имени' for _, uid, name, _, _ in answers}
    if me not in players:
        return None

    questions = await session.execute(
        select(Question.id, Question.date, Competition.name, Question.body, Question.answer, Competition.id)
        .join(Competition).where(period).order_by(Question.date, Question.id)
    )
    rounds = {qid: Round(day, competition, body, solution, cid)
              for qid, day, competition, body, solution, cid in questions}
    for qid, uid, _, correct, answer in answers:
        q = rounds[qid]
        if uid in q.results:
            continue
        q.results[uid] = correct
        if correct is False:
            version = ' '.join(answer.casefold().replace('ё', 'е').split()).strip(' .!?')
            if version not in ('не знаю', 'хз', 'пас') and any(c.isalnum() for c in version):
                q.wrong[uid] = version

    # Distributed pool questions reuse the pool ID. Hand-written ones can have
    # colliding IDs, so require the original text too (a handout may precede it).
    pool = select(Question.id).join(QuestionPool, QuestionPool.id == Question.id).where(
        period, func.strpos(Question.body, QuestionPool.body) > 0)
    feedback = await session.execute(
        select(QuestionFeedback.question_id, QuestionFeedback.user_id, QuestionFeedback.liked)
        .where(QuestionFeedback.question_id.in_(pool)))
    for qid, uid, liked in feedback:
        rounds[qid].votes[uid] = liked

    for table, key, model, label, attr in (
        (question_authors, question_authors.c.author_id, Author, Author.name, 'authors'),
        (question_tournaments, question_tournaments.c.tournament_id, Tournament, Tournament.title, 'tournaments'),
    ):
        rows = await session.execute(
            select(table.c.question_id, label).join(model, model.id == key)
            .where(table.c.question_id.in_(pool)).order_by(label))
        for qid, name in rows:
            getattr(rounds[qid], attr).append(name)
    return me, players, list(rounds.values())
