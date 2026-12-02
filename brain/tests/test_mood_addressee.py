from ash.mood import detect_mood
from ash.sessions import Session


def test_mood():
    assert detect_mood("hello") == "neutral"
    assert detect_mood("quick, what's next") == "rushed"
    assert detect_mood("I'm so stressed about this deadline") == "stressed"
    assert detect_mood("my uncle passed away last night") == "serious"
    assert detect_mood("haha that was fun") == "relaxed"
    assert detect_mood("whatever", hint="stressed") == "stressed"


def test_addressee_rules(ash):
    check = ash.addressee.rules
    s = Session("x")
    assert check("what's the time", s, wake=True).to_ash
    assert check("Ash, what's on today?", s, False).to_ash
    assert check("thanks, Ash", s, False).to_ash
    assert not check("Tunde, pass me the salt", s, False).to_ash
    assert not check("we should get cash later", s, False).to_ash
    assert not check("that was a smash hit", s, False).to_ash
    assert check("remind me to call mum", s, False) is None  # ambiguous: model decides
    s.follow_up_until = 9e18
    assert check("and also tomorrow", s, False).to_ash
