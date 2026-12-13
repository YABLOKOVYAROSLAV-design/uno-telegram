import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

COLORS = "rbgy"
TITLES = ["Господин", "долбаеб", "хуесос", "ебанат", "уебок", "пидормот", "Заслуженный Гондон Уно [ЗГУ]"]
rng = secrets.SystemRandom()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def today():
    return datetime.now(ZoneInfo("Europe/Moscow")).date().isoformat()


def lobby():
    return dict(phase="lobby", players=[], names={}, hands={}, places=[], pending=None,
                notice="Собираемся за столом", rev=0)


def paired(s):
    return s.get("mode") == "duo"


def balance(s, shuffle=False):
    players = list(s["players"])
    if shuffle:
        rng.shuffle(players)
    old = {} if shuffle else s.get("teams", {})
    teams = {p: old[p] for p in players if p in old}
    for p in players:
        if p not in teams:
            teams[p] = min((0, 1), key=lambda side: list(teams.values()).count(side))
    s["teams"] = teams


def pending_finish(s):
    q = s.get("pending")
    if not q or s["hands"][q]:
        return False
    if paired(s):
        return any(s["teams"][p] == s["teams"][q] for p in s["places"])
    return len(s["places"]) == len(s["players"]) - 2


def deal(s):
    if paired(s):
        require(len(s["players"]) == 4, "Для игры 2 на 2 нужны четверо")
        balance(s)
        side = s["teams"][s["players"][0]]
        left = [p for p in s["players"] if s["teams"][p] == side]
        right = [p for p in s["players"] if s["teams"][p] != side]
        require(len(left) == len(right) == 2, "Нужны две полные пары")
        s["players"] = [left[0], right[0], left[1], right[1]]
    cards = [c + v for c in COLORS for v in "0123456789SRD123456789SRD"]
    cards += ["wC", "wF"] * 4
    rng.shuffle(cards)
    first = next(i for i, card in enumerate(cards) if card[1].isdigit())
    top = cards.pop(first)
    s.update(phase="game", deck=cards, pile=[top], color=top[0], direction=1,
             turn=s["players"][0], penalty=0, forced=None, notice="Карты розданы")
    s["hands"] = {p: [cards.pop() for _ in range(s.get("initial",7))] for p in s["players"]}


def draw(s, p):
    if not s["deck"]:
        s["deck"] = s["pile"][:-1]
        rng.shuffle(s["deck"])
        s["pile"] = s["pile"][-1:]
    if s["deck"]:
        card = s["deck"].pop()
        s["hands"][p].append(card)
        return card


def fits(s, card):
    return card[0] in ("w", s["color"]) or card[1] == s["pile"][-1][1]


def advance(s, p, steps):
    i = s["players"].index(p)
    for _ in range(steps):
        while True:
            i = (i + s["direction"]) % len(s["players"])
            if s["players"][i] not in s["places"] and s["hands"][s["players"][i]]:
                break
    return s["players"][i]


def settle(s):
    pending = s["pending"]
    if pending and not s["hands"][pending]:
        s["places"].append(pending)
    s["pending"] = None
    if paired(s):
        for side in (0, 1):
            team = [p for p in s["players"] if s["teams"][p] == side]
            if all(p in s["places"] for p in team):
                s.update(winners=team, phase="done", day=today())
                return True
        return False
    if len(s["places"]) == len(s["players"]) - 1:
        s["places"].extend(p for p in s["players"] if p not in s["places"])
        s["phase"] = "done"
        s["day"] = today()
        return True
    return False


def manager(s,p):
    return p in s["players"] and (s["players"][0]==p or s.get("deputy")==p)


def act(s, p, name, a):
    op = a["op"]
    if op == "join":
        require(not s.get("locked") or p in s["players"], "Ведущий закрыл вход")
        require(s["phase"] == "lobby" and len(s["players"]) < (4 if paired(s) else 10), "Стол закрыт")
        require(p not in s.get("expelled", []), "Ведущий исключил вас из этого лобби")
        if p not in s["players"]:
            s["players"].append(p)
        s["names"][p] = name
        return
    require(p in s["players"], "Сначала зайдите за стол")
    if op == "reset_lobby":
        require(manager(s,p), "Только ведущий может пересоздать лобби")
        revision = s["rev"]
        s.clear()
        s.update(lobby(), rev=revision)
        act(s, p, name, {"op":"join"})
        return
    if op == "restore":
        require(s["phase"] == "lobby" and manager(s,p), "Вернуть игрока может только ведущий в лобби")
        target = a.get("target")
        require(target in s.get("expelled", []), "Игрок уже вернулся или лобби изменилось")
        require(len(s["players"]) < (4 if paired(s) else 10), "За столом нет свободных мест")
        s["expelled"].remove(target)
        s["players"].append(target)
        s["names"][target] = s.get("expelled_names", {}).pop(target, f"Игрок {target}")
        return
    if op == "kick":
        target = a.get("target")
        require(s["phase"] == "lobby" and manager(s,p), "Только ведущий может исключать из лобби")
        require(target in s["players"][1:] and target != p, "Выберите другого участника")
        s["players"].remove(target)
        s.setdefault("expelled_names", {})[target] = s["names"].pop(target)
        s.setdefault("expelled", []).append(target)
        return
    if op == "start":
        require(s["phase"] == "lobby" and manager(s,p) and len(s["players"]) >= 2, "Нужно минимум два игрока и ведущий")
        deal(s)
        return
    require(s["phase"] == "game", "Партия уже завершена")
    if op == "catch":
        q = s["pending"]
        require(q and q != p and p not in s["places"], "Все объявили Уно вовремя")
        require(not paired(s) or s["teams"][p] != s["teams"][q], "Ловить можно только соперника")
        for _ in range(2):
            draw(s, q)
        s["pending"] = None
        s["notice"] = s["names"][q] + " забыл(а) Уно! Штраф — две карты."
        return
    require(p == s["turn"], "Сейчас ход другого игрока")
    if op == "confirm":
        require(pending_finish(s), "Партия ещё идёт")
        settle(s)
        return
    require(op in ("play", "draw"), "Неизвестный ход")
    if settle(s):
        return
    hand = s["hands"][p]
    if op == "draw":
        if s["penalty"]:
            card = draw(s, p)
            remaining = s.get("remaining", s["penalty"]) - 1
            if card and remaining and (s["deck"] or len(s["pile"]) > 1):
                s["remaining"] = remaining
                s["notice"] = f"Штрафной добор: осталось {remaining}"
                return
            s.pop("remaining", None)
            s["penalty"] = 0
        else:
            require(not any(fits(s, c) for c in hand), "У вас есть подходящая карта")
            card = draw(s, p)
            if card and fits(s, card):
                s["forced"] = card
                s["notice"] = "Сыграйте взятую карту."
                return
            if card and (s["deck"] or len(s["pile"]) > 1):
                s["notice"] = "Карта не подошла. Возьмите ещё одну."
                return
        s["turn"] = advance(s, p, 1)
        s["notice"] = s["names"][p] + " завершил(а) добор"
        return
    require("remaining" not in s, "Закончите штрафной добор")
    cards = a.get("cards")
    require(isinstance(cards, list) and 0 < len(cards) <= len(hand), "Выберите карты")
    for c in cards:
        require(c in hand and c[1] == cards[0][1], "Проверьте выбранные карты")
        hand.remove(c)
    first = cards[0]
    required = {2: "D", 4: "F"}.get(s["penalty"])
    require(first[1] == required if required else fits(s, first), "Первая карта не подходит")
    require(not s["forced"] or s["forced"] == first, "Начните со взятой карты")
    color = a.get("color") if first[0] == "w" else cards[-1][0]
    require(color in list(COLORS), "Выберите цвет")
    s["pile"].extend(cards)
    s.update(color=color, forced=None, penalty={"D": 2, "F": 4}.get(first[1], 0))
    missing = (len(hand) == 1 or (not hand and len(cards) > 1)) and not a.get("uno")
    if missing:
        s["pending"] = p
    elif not hand:
        s["places"].append(p)
        if settle(s):
            return
    steps = 1
    if first[1] == "S":
        steps += len(cards)
    if first[1] == "R":
        if len(cards) % 2:
            s["direction"] *= -1
        if len(s["players"]) - len(s["places"]) == 2:
            steps += len(cards)
    s["turn"] = advance(s, p, steps)
    s["notice"] = s["names"][p] + (" объявляет Уно!" if a.get("uno") else " играет") + " · карт: " + str(len(cards))
