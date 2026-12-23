"""Dependency-free paraphrase relevance for recall without an embedding model.

Lexical search alone cannot connect "what food should I avoid?" with "I am
allergic to peanuts." because the two share no word. A real embedding model
(``atmem[semantic]`` or a configured local Ollama) is the right tool; this
module is the deterministic fallback that ships in every install.

It scores how well a memory covers the *content words* of a query, where a
query word counts as covered by

* the same word after light stemming (``allergies`` / ``allergic``),
* a morphological neighbour that shares a long common prefix
  (``deploy`` / ``deployment``), or
* a shared everyday concept from a small, general lexicon (``food`` covers
  ``peanuts``; ``avoid`` covers ``allergic``).

Scores are absolute in ``[0, 1]`` (unlike max-normalized BM25), which is what
lets ``Memory.search`` apply a Mem0-style relevance floor. The lexicon is
general-purpose personal and work vocabulary; it never encodes one
application's data.
"""

from __future__ import annotations

from functools import lru_cache
import re

PARAPHRASE_VERSION = "concept-coverage-v1"

EXACT_WEIGHT = 1.0
MORPHOLOGY_WEIGHT = 0.85
SYNONYM_WEIGHT = 0.85
CONCEPT_WEIGHT = 0.7

_TOKEN_RE = re.compile(r"[^\W_]+(?:'[^\W_]+)?", re.UNICODE)

# Function words and question scaffolding that carry no topic.
_STOPWORDS = frozenset(
    """
    a about above after again all am an and any anything are as at be because
    been before being below between both but by can could did do does doing
    down during each else ever few for from further had has have having he her
    here hers herself him himself his how i i'd i'll i'm i've if in into is it
    it's its itself just let me mine more most my myself no nor not now of off
    on once only or other our ours ourselves out over own same she should so
    some something such than that that's the their theirs them themselves then
    there these they this those through to too under until up us very was we
    were what what's whats when where which while who whom why will with would
    you your yours yourself yourselves im ive
    actually also already currently still really please tell know knows
    remember recall said say says told mentioned think thing things stuff
    kind sort type user user's anymore lately recently usually generally
    go goes going went gone get gets getting got make makes made use uses
    used using out allowed allow allows set put putting one ones much many
    most every always often need needs want wants maybe
    """.split()
)

# Everyday concepts. A word may belong to more than one concept.
_CONCEPTS: dict[str, str] = {
    "food": """
        food foods eat eats eating ate eaten meal meals lunch dinner breakfast
        brunch snack snacks cook cooking cooked recipe recipes cuisine dish
        dishes diet dietary restaurant restaurants peanut peanuts nut nuts
        almond almonds shellfish shrimp prawn prawns crab lobster fish seafood
        dairy milk lactose cheese butter egg eggs gluten wheat bread pasta
        noodle noodles pizza burger burgers sandwich sushi meat beef pork lamb
        chicken bacon vegetarian vegan fruit fruits apple apples banana
        vegetable vegetables salad rice soup curry chocolate dessert desserts
        cake candy sugar spicy soy tofu coffee tea drink drinks beverage
        beverages wine beer alcohol taste tastes hungry kosher halal cilantro
        mushroom mushrooms onion garlic tomato strawberries strawberry herb
        herbs spice spices
        """,
    "aversion": """
        avoid avoids avoiding avoided allergic allergy allergies intolerant
        intolerance dislike dislikes hate hates hated cannot can't never
        unable forbidden banned restricted restriction restrictions sick
        reaction anaphylaxis epipen afraid fear phobia allergen allergens
        """,
    "health": """
        health healthy medical doctor doctors medication medications medicine
        medicines pill pills prescription allergic allergy allergies condition
        diagnosis diagnosed diabetes diabetic asthma hospital symptom symptoms
        illness ill sick therapy therapist dentist injury injured surgery
        blood pressure migraine migraines disease clinic nurse vitamin
        vitamins insulin metformin ibuprofen aspirin paracetamol antibiotic
        antibiotics inhaler statin statins antihistamine
        """,
    "pet": """
        pet pets dog dogs puppy puppies cat cats kitten kittens hamster parrot
        bird birds rabbit bunny animal animals vet veterinarian terrier
        retriever labrador poodle
        """,
    "family": """
        family families wife husband partner spouse son sons daughter
        daughters child children kid kids mother mom mum father dad sister
        sisters brother brothers sibling siblings parent parents grandmother
        grandma grandfather grandpa aunt uncle cousin cousins baby married
        wedding fiance fiancee girlfriend boyfriend niece nephew
        """,
    "work": """
        work works working worked job jobs career employer employers company
        companies office colleague colleagues coworker coworkers boss manager
        team teams profession occupation engineer engineers developer
        developers designer teacher nurse startup salary hired employed
        employment role position contractor freelance freelancer client
        clients report reports
        """,
    "residence": """
        live lives living lived home house apartment flat address city town
        country moved move moving reside resides resident located based
        neighborhood neighbourhood suburb hometown
        """,
    "travel": """
        travel travels traveling travelling trip trips vacation vacations
        holiday holidays flight flights fly flying airport airports airline
        airlines hotel hotels visit visiting visited abroad passport tour
        journey seat seats aisle window plane planes aboard
        """,
    "leisure": """
        hobby hobbies fun free weekend weekends leisure enjoy enjoys play
        plays playing sport sports game games gaming gamer basketball football
        soccer tennis golf cricket baseball hockey running hiking hike cycling
        swim swimming chess guitar piano painting drawing reading photography
        yoga gym climbing ski skiing surf surfing knitting gardening camping
        fishing
        """,
    "music": """
        music musical song songs band bands artist artists album albums
        concert concerts listen listening guitar piano drums jazz rock pop
        classical singer playlist spotify instrument instruments violin
        cello saxophone
        """,
    "media": """
        movie movies film films show shows series tv television book books
        novel novels author authors read reading watch watching podcast
        podcasts netflix anime documentary
        """,
    "schedule": """
        schedule scheduled schedules day days monday mondays tuesday tuesdays
        wednesday wednesdays thursday thursdays friday fridays saturday
        saturdays sunday sundays weekday weekdays weekly daily morning
        mornings afternoon evening evenings night nights calendar meeting
        meetings appointment appointments deadline deadlines date dates
        standup timezone time times
        """,
    "release": """
        deploy deploys deployed deploying deployment deployments release
        releases released releasing ship ships shipped shipping rollout
        rollouts launch launches launched production prod publish published
        rollback hotfix freeze
        """,
    "editor": """
        editor editors ide vim neovim emacs vscode helix sublime intellij
        pycharm xcode terminal shell
        """,
    "programming": """
        language languages python javascript typescript rust golang java
        kotlin swift ruby haskell scala elixir php code coding program
        programming framework frameworks library libraries
        """,
    "contact": """
        contact email emails mail phone number call calls text texts message
        messages reach slack telegram whatsapp
        """,
    "age": """
        birthday birthdays born birth age aged old years anniversary
        """,
    "vehicle": """
        car cars vehicle vehicles drive drives driving automobile truck bike
        bicycle motorcycle commute commutes tesla toyota honda
        """,
    "spoken_language": """
        speak speaks speaking spoken english spanish french german italian
        chinese mandarin cantonese japanese korean persian farsi arabic hindi
        portuguese russian dutch fluent bilingual accent
        """,
    "education": """
        school schools university universities college degree degrees study
        studies studied studying student students graduate graduated major
        phd masters course courses class classes
        """,
    "finance": """
        money budget budgets bank banking pay paid salary price prices cost
        costs expensive cheap afford finance finances savings invest
        investing investment billing invoice invoices payment payments
        subscription subscriptions charge charges
        """,
    "sleep": """
        sleep sleeps sleeping bedtime wake wakes waking insomnia nap naps
        tired bed beds
        """,
    "fitness": """
        exercise exercises workout workouts gym run runs running fitness
        training lift lifting weights yoga cardio marathon
        """,
    "infrastructure": """
        database databases postgres postgresql mysql sqlite redis server
        servers cloud aws gcp azure kubernetes docker cluster service services
        api backend
        """,
    "style": """
        tone style concise verbose formal casual brief detailed format
        formatting bullet bullets markdown terse answer answers reply replies
        response responses short length wording
        """,
    "appearance": """
        theme themes dark light mode font fonts color colors colour colours ui
        interface app apps screen
        red blue green yellow purple orange black white pink teal
        """,
    "weather": """
        weather cold hot warm rain rainy snow sunny temperature climate winter
        summer spring autumn
        """,
}

# Tight synonym groups (near-interchangeable words), scored above a shared
# broad concept. Each line is one group.
_SYNONYMS = """
    boss manager managers supervisor supervisors
    job jobs occupation profession career
    kid kids child children son sons daughter daughters
    present presents gift gifts
    home house residence
    city town
    car cars vehicle vehicles automobile
    medication medications medicine medicines pill pills prescription drug drugs
    sleep bed bedtime
    fun hobby hobbies leisure pastime
    weekend weekends saturday saturdays sunday sundays
    release releases deploy deploys deployment ship shipping rollout launch
    ide editor editors
    prod production
    answer answers reply replies response responses
    money savings saving funds cash
    plane planes flight flights airplane aircraft
    herb herbs cilantro coriander basil parsley mint oregano thyme rosemary dill
    pet pets dog dogs cat cats puppy kitten
    dislike dislikes hate hates detest
    allergy allergies allergic intolerance intolerant
    sibling siblings sister sisters brother brothers
    wife husband spouse partner
    theme themes mode
    instrument instruments piano guitar violin drums cello
""".strip().splitlines()

_MIN_PREFIX = 5


_SPELLINGS = {"colour": "color", "colours": "color", "favourite": "favorite", "favourites": "favorite", "fav": "favorite", "fave": "favorite"}


@lru_cache(maxsize=65536)
def stem(token: str) -> str:
    """Light, deterministic English suffix stripping."""
    value = token.lower().replace("'", "")
    value = _SPELLINGS.get(value, value)
    if value.endswith("s") and token.lower().endswith("'s"):
        value = value[:-1]
    for suffix, replacement in (
        ("ically", ""),
        ("ations", "ate"),
        ("ation", "ate"),
        ("ments", ""),
        ("ment", ""),
        ("ings", ""),
        ("ing", ""),
        ("ies", "y"),
        ("ied", "y"),
        ("ed", ""),
        ("es", ""),
        ("s", ""),
    ):
        if value.endswith(suffix) and len(value) - len(suffix) >= 3:
            value = value[: len(value) - len(suffix)] + replacement
            break
    if len(value) > 4 and value.endswith("ic"):
        value = value[:-2]
    if len(value) > 4 and value.endswith("y"):
        value = value[:-1]
    return value


@lru_cache(maxsize=1)
def _concept_index() -> tuple[dict[str, frozenset[str]], dict[str, tuple[str, ...]]]:
    by_stem: dict[str, set[str]] = {}
    words: dict[str, tuple[str, ...]] = {}
    for concept, text in _CONCEPTS.items():
        members = tuple(dict.fromkeys(text.split()))
        words[concept] = members
        for word in members:
            by_stem.setdefault(stem(word), set()).add(concept)
    return {key: frozenset(value) for key, value in by_stem.items()}, words


def content_terms(text: str) -> list[str]:
    """Stemmed topic words of ``text`` in order, without stopwords."""
    terms: list[str] = []
    for token in _TOKEN_RE.findall(text.lower()):
        if token in _STOPWORDS or len(token) < 2:
            continue
        stemmed = stem(token)
        if stemmed and stemmed not in _STOPWORDS:
            terms.append(stemmed)
    return terms


def topic_tokens(tokens: list[str]) -> list[str]:
    """Drop filler words ("go", "use", "most") from lexical query tokens.

    Falls back to the original tokens when every token is filler, so a
    query never loses its lexical channel entirely.
    """
    kept = [token for token in tokens if token not in _STOPWORDS]
    return kept or list(tokens)


@lru_cache(maxsize=1)
def _synonym_index() -> tuple[dict[str, frozenset[int]], tuple[tuple[str, ...], ...]]:
    groups = tuple(tuple(line.split()) for line in _SYNONYMS if line.strip())
    by_stem: dict[str, set[int]] = {}
    for index, group in enumerate(groups):
        for word in group:
            by_stem.setdefault(stem(word), set()).add(index)
    return {key: frozenset(value) for key, value in by_stem.items()}, groups


def synonyms_for(term: str) -> frozenset[int]:
    return _synonym_index()[0].get(term, frozenset())


def concepts_for(term: str) -> frozenset[str]:
    return _concept_index()[0].get(term, frozenset())


def _morphological(left: str, right: str) -> bool:
    if left == right:
        return True
    shorter = min(len(left), len(right))
    if shorter < _MIN_PREFIX:
        return False
    common = 0
    for a, b in zip(left, right):
        if a != b:
            break
        common += 1
    return common >= _MIN_PREFIX and common >= 0.8 * shorter


QUERY_COVERAGE_WEIGHT = 0.8
DOCUMENT_FOCUS_WEIGHT = 0.2


@lru_cache(maxsize=32768)
def _profile(text: str) -> tuple[tuple[str, ...], frozenset[str], frozenset[str], frozenset[int],
                                 dict[str, tuple[str, ...]]]:
    """Topic words of ``text`` analysed once: ordered unique terms, their set,
    concepts, synonym groups, and terms grouped by their first ``_MIN_PREFIX``
    letters (a morphological match needs that common prefix)."""
    ordered = tuple(dict.fromkeys(content_terms(text)))
    concepts: set[str] = set()
    synonyms: set[int] = set()
    prefixes: dict[str, list[str]] = {}
    for term in ordered:
        concepts.update(concepts_for(term))
        synonyms.update(synonyms_for(term))
        if len(term) >= _MIN_PREFIX:
            prefixes.setdefault(term[:_MIN_PREFIX], []).append(term)
    return (ordered, frozenset(ordered), frozenset(concepts), frozenset(synonyms),
            {key: tuple(value) for key, value in prefixes.items()})


def _near(term: str, prefixes: dict[str, tuple[str, ...]]) -> bool:
    """``any(_morphological(term, other) for other in ...)`` for terms of a different spelling."""
    if len(term) < _MIN_PREFIX:
        return False
    return any(_morphological(term, other) for other in prefixes.get(term[:_MIN_PREFIX], ()))


def paraphrase_score(query: str, document: str) -> float:
    """Query coverage, blended with how focused the document is on the query.

    ``0.8 * coverage + 0.2 * focus``: coverage is the weighted fraction of the
    query's topic words the document covers; focus is the fraction of the
    document's topic words that relate to some query word, which breaks ties
    in favour of memories that are *about* the question. Both are zero when
    nothing relates, so the score stays an absolute relevance.
    """
    query_terms, query_set, query_concepts, query_synonyms, query_prefixes = _profile(query)
    if not query_terms:
        return 0.0
    _, document_terms, document_concepts, document_synonyms, document_prefixes = _profile(document)
    if not document_terms:
        return 0.0
    total = 0.0
    for term in query_terms:
        if term in document_terms:
            total += EXACT_WEIGHT
        elif _near(term, document_prefixes):
            total += MORPHOLOGY_WEIGHT
        elif synonyms_for(term) & document_synonyms:
            total += SYNONYM_WEIGHT
        elif concepts_for(term) & document_concepts:
            total += CONCEPT_WEIGHT
    if total == 0.0:
        return 0.0
    related = sum(
        1
        for term in document_terms
        if term in query_set
        or _near(term, query_prefixes)
        or synonyms_for(term) & query_synonyms
        or concepts_for(term) & query_concepts
    )
    coverage = total / len(query_terms)
    focus = related / len(document_terms)
    return round(QUERY_COVERAGE_WEIGHT * coverage + DOCUMENT_FOCUS_WEIGHT * focus, 6)


def expansion_terms(query: str, *, limit: int = 96) -> list[str]:
    """Lexicon words related to the query's concepts, for candidate nomination.

    These terms widen which records full-text search *nominates*; they never
    contribute to a relevance score on their own.
    """
    _, words = _concept_index()
    _, groups = _synonym_index()
    terms = content_terms(query)
    concepts: list[str] = []
    for term in terms:
        for concept in sorted(concepts_for(term)):
            if concept not in concepts:
                concepts.append(concept)
    ordered: list[tuple[str, ...]] = [
        groups[index] for term in terms for index in sorted(synonyms_for(term))
    ]
    ordered.extend(words[concept] for concept in concepts)
    expanded: list[str] = []
    seen: set[str] = set()
    for group in ordered:
        for word in group:
            if word in seen or "'" in word:
                continue
            seen.add(word)
            expanded.append(word)
            if len(expanded) >= limit:
                return expanded
    return expanded
