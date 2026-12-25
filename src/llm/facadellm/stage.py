"""What is physically true in the room, and what the two bodies do.

lean.Brief.facts() tells the writer what is true here. `verbs()` says which actions make sense for a character now, `body()` adds the
obvious actions the model left out, from the text and the mood. `fix_period()` keeps the evening in 2005.
"""
import random
import re

YEAR = 2005
LOOKS = "Trip wears a green sweater and grey trousers, Grace a light blue sleeveless top and grey trousers: no suit, no tie, no jacket, no dress"
WHOM = {"grace": "Grace", "trip": "Trip"}
OTHER = {"grace": "trip", "trip": "grace"}

GESTURES = ("cross_arms", "hands_on_hips", "open_arms", "point", "shrug", "plead", "dismiss", "suggest", "think", "clear_throat")
MOVES = ("approach_player", "approach_spouse", "step_back", "turn_away", "face_spouse", "face_player")
PLACES = {"go_bar": "at the bar", "go_window": "at the window", "go_couch": "by the couch", "go_kitchen": "in the kitchen, out of sight",
          "storm_kitchen": "in the kitchen, out of sight", "go_italy_picture": "at the Italy photograph", "go_wedding_picture": "at the wedding picture",
          "go_paintings": "at the paintings", "go_door": "at the front door", "go_phone": "at the phone"}
STAY = 28.0             # seconds a go_* verb keeps somebody at that place
MIX = 50.0              # seconds Trip needs to mix and serve
NO_SHOW = 85.0          # after this long the game would have reported glasses: something went wrong, forget the drinks

# words in a line -> object to look at (ACT look_at)
LOOK = [(r"\b(couch|sofa)\b", "couch"), (r"\b(wedding (?:picture|photo)|at the wedding)\b", "weddingPicture"), (r"\bitaly\b", "italyPicture"),
        (r"\b(brass bull|the bull)\b", "brassbull"), (r"\b(little tree|the tree)\b", "littleTreePainting"), (r"\bmao\b", "maoPainting"),
        (r"\b(big painting|abstract)\b", "bigAbstractPainting"), (r"\bthe rug\b", "rug"), (r"\bthe plant\b", "plant"), (r"\beight ?ball\b", "eightball"),
        (r"\b(the phone|answering machine|the machine)\b", "phone"), (r"\b(armoire|closet)\b", "cabinet"), (r"\b(the window|the view|the city|skyline)\b", "viewWindow"),
        (r"\b(the bar|the bottles?)\b", "bar"), (r"\b(the front door|the elevator)\b", "frontDoor"), (r"\b(sketch(?:es)?|gowns?)\b", "gownsketch1")]
LOOK = [(re.compile(a, re.I), b) for a, b in LOOK]

DRINK = r"(?:drink|glass|martini|merlot|wine|scotch|whisk(?:e)?y|vodka|gin|cocktail|champagne|bottle|sangria|negroni|manhattan|bourbon|round|double|something (?:cold|strong|stronger|nice))"
PROMISE = re.compile(
    r"\b(?:let me|i'?ll|i(?:'m| am) (?:going to|gonna)|lemme|allow me to|time to|i can|i was about to)\b[^.?!]{0,30}\b(?:pour|mix|fix|make|get|open|build|shake|stir|start)\b[^.?!]{0,40}(?:\b%s|\b(?:you one|a real one|us all one)\b)"
    r"|\blet me (?:pour|mix)\b|\b%ss?\b[^.?!]{0,12}\bcoming (?:right )?up\b|\bi(?:'m| am) (?:pouring|mixing|making (?:you|us|the drinks|drinks)|getting (?:the ice|your drink|you a drink))\b" % (DRINK, DRINK), re.I)
ORDER = re.compile(r"\btrip\b[^.?!]{0,30}\b(?:make|get|pour|fix|mix|give)\b[^.?!]{0,30}\b%s|\b(?:make|get|pour|fix) (?:him|her|them|us|(?:the |our )?\w+) (?:a|some|one|something)\b[^.?!]{0,20}" % DRINK, re.I)
WANTS_DRINK = re.compile(r"\b(?:drinks?|vodkas?|beers?|wines?|martinis?|whisk(?:e)?ys?|scotch|gin|rum|tequila|cocktails?|champagne|thirsty|booze|bourbon|margaritas?|shots?|corkscrew|a toast"
                         r"|(?:get|getting|got|be) (?:\w+ )?(?:hammered|wasted|drunk|tipsy|smashed|plastered)|pour (?:me|us|it|them|one|some|the))\b", re.I)
# only about drinks when drinks were the subject a moment ago: "go then", "hurry up", "where are they"
GO_ON = re.compile(r"\b(?:pour|go then|then go|go on then|go get|go ahead|get (?:them|it|one|some)|hurry|come on|do it|still waiting|i(?:'?m| am) waiting|where(?:'s| is| are) (?:it|they|mine|my|the|our)|yes please|sure|please)\b", re.I)
AGAIN = re.compile(r"\b(?:another|refill|top (?:you|that|it) (?:up|off)|fill (?:you|that|it) up|fresh|second|one more|a new)\b", re.I)
DRINKS = re.compile(r"\b(?:drinks?|glass(?:es)?|martinis?|merlot|wine|scotch|whisk(?:e)?y|vodka|gin|cocktails?|champagne|bottle|corkscrew|bourbon|toast|pour(?:ed|ing)?)\b", re.I)
# anybody, not only Trip, says that the drinks are on their way: then somebody has to go
ON_THE_WAY = re.compile(
    r"\b(?:i'?m|i am|we'?re|i'?ll|i will|we'?ll|let me|lemme|let'?s|i can)\b(?! (?:not|never))[^.?!]{0,28}\b(?:get|getting|grab|grabbing|fetch|fetching|find|finding|pour|pouring|mix|mixing|open|opening|fix|fixing"
    r"|make|making|bring|bringing|have|drink|start with|stick to)\b[^.?!]{0,28}\b(?:glasses|glass|drinks?|corkscrew|ice|bottle|champagne|wine|martinis?|scotch|whisk(?:e)?y|vodka|gin|cocktails?)\b"
    r"|\bi(?:'?ve got| have) (?:a|the|some) (?:\w+ )?(?:bottle|corkscrew|glasses|martinis?|wine|champagne)\b|\b(?:pour|open) (?:the|those|that|some) (?:\w+ )?(?:drinks?|champagne|wine|bottle|glasses)\b"
    r"|\bthe corkscrew\b|\bdrinks?\b[^.?!]{0,20}\b(?:coming|on (?:the|their) way)\b|\btime for (?:a|the) (?:drink|toast)\b", re.I)
NO_DRINK = re.compile(r"\b(?:no (?:thanks|thank you|drinks?|alcohol)|don'?t (?:want|drink)|do not drink|not thirsty|i'?m sober|nothing for me|did ?n.?t drink|did not drink)\b", re.I)
KITCHEN = re.compile(r"\b(?:let me|i'?ll|i(?:'m| am) going to)\b[^.?!]{0,30}\b(?:check (?:on )?the (?:oven|food|chicken|kitchen)|get (?:the|some|you some|you a glass of) (?:ice|water|cheese|food|snacks|glass of water)|be right back|be in the kitchen)", re.I)
# claims that a drink exists or was drunk
CLAIM = re.compile(r"\b(?:it'?s the (?:champagne|wine|scotch|gin|vodka|drink|martini)s?|(?:your|her|his|my|our) (?:glass|drink|martini|wine|champagne)|you(?:'ve| have)? (?:had (?:a|one|two|three|too many|too much|enough)\b(?! nap| dog| day| point| chance| good)|drunk|finished your)|(?:another|second|third) (?:drink|glass|round|one)|"
                   r"refill|top (?:you|that|it) (?:up|off)|cheers|drink up|sip (?:it|that)|how(?:'s| is) (?:the|your) (?:drink|wine|martini)|while it'?s cold)\b", re.I)

POURS = ("make_drinks", "refill")       # the only actions that really pour; go_bar is a walk
HINT = 20.0             # so long a yes from the couple is an answer to a line with a drink in it that nobody could make sense of
THIRST = 180.0          # so long a wish for a drink stays open when nobody has said no
BAR = 85.0              # so long after the last sign of life from the bar a drink may still come

# ---- the guest: "another one please" is a wish, "you make good drinks" is not
_D = r"(?:drinks?|glass(?:es)?(?! of (?:water|milk|juice))|vodkas?|beers?|wines?|merlot|martinis?|whisk(?:e)?ys?|scotch|gin|rum|tequila|cocktails?|champagne|booze|bourbon|margaritas?|shots?(?! (?:at|in))|pints?|sangria|alcohol|liquor|something (?:strong|stronger|cold))"
_DRUNK = r"(?:hammered|wasted|drunk|tipsy|smashed|plastered)"
STOP = re.compile(r"[,.;!?]+|\bbut\b", re.I)
CLAUSE = re.compile(r"\b(?=(?:just )?(?:give|pour|get|make|bring|mix) (?:me|us)\b|let'?s\b|i (?:want|need)\b|i'?d (?:like|love)\b)", re.I)
HANGS = re.compile(r"(?:\bnot|n'?t|\bnever|\bto|\band|\bor|\bcan|\bcould|\bwill|\bwould|(?<!thank )\byou|\bif)\s*$", re.I)      # "don't | give me a drink" is one clause
NOT_NO = re.compile(r"\b(?:why (?:don'?t|not|can'?t|won'?t|didn'?t)(?: (?:you|we|i))?|(?:can'?t|won'?t) (?:i|we|you)|(?:didn'?t|don'?t|aren'?t|weren'?t) you (?:want|going|gonna|supposed|about) to|don'?t (?:we|you) (?:have|got)|wouldn'?t (?:mind|say no to)|would not (?:mind|say no to)|not (?:drunk|tipsy) enough)\b", re.I)
LACKS = re.compile(
    r"\b(?:have|has|had|got|'ve|there'?s|there (?:is|are)|still|with|see|i'?m the only one with) (?:got |still )?(?:no|nothing) (?:%s|to drink)\b(?! problem| issue)|\b(?:don'?t|didn'?t|haven'?t|never) (?:even )?(?:have|had|get|got|gotten) (?:a|an|any|my|one)\b(?: \w+)?(?: %s)\b(?! problem| issue)"
    r"|\b(?:where(?:'?s| is| are| did)|what about|you (?:still )?(?:forgot|owe me)) (?:my|our|the|a|that|those)(?: \w+)? %s\b|\b(?:my|this|the|our) (?:\w+ )?(?:%s|cup)(?:'s| is|s are| are)? (?:all |already |completely |nearly |almost )?(?:empty|gone|finished|out)\b"
    r"|\bempty glass\b|\bi'?m (?:all )?(?:out of|without) (?:a )?%s\b|\b(?:finished|emptied) (?:my|the|this) (?:\w+ )?%s\b"
    r"|\b(?:did(?:n'?t| not)|have(?:n'?t| not)|never|nobody|no one)(?: has| have)? (?:even |ever |yet )?(?:g[ia]ven?|brought|bring|pour(?:ed)?|g[eo]t|gotten|ma[dk]e|offer(?:ed)?) (?:me|us) (?:a|an|any|my|one|another|the|our)(?: \w+)? %s\b(?! problem| issue)" % ((_D,) * 7), re.I)
ASKS = re.compile(
    r"\b(?:give|gimme|hook (?:me|us) up|get|pour|make|mix|fix|bring|hand|pass|fetch|grab|serve|open|wants?|needs?|could (?:really |sure |totally )?(?:use|go for|do with|murder)|ready for|earned|deserve|promised(?: me)?|surprise me with|\bi (?:said (?:that )?i )?(?:wanted|asked for|ordered)|would (?:like|love|kill for)|\bi'?d (?:really |also |rather )?(?:like|love|take|have|kill for)|how about|what about|time for|more|another|any"
    r"|(?:let'?s|let me|can (?:i|we)|could (?:i|we)|may i|i'?ll|i will|to|gonna) (?:\w+ ){0,2}(?:have|take|do|try))\b[^.?!]{0,28}\b%s\b"
    r"|\b%s(?: \w+)? (?:(?:would|'d|will|might) (?:be (?:so |really |very )?(?:nice|good|great|lovely|perfect|fine|awesome|amazing|wonderful)|do nicely|help|hit the spot)|sounds? (?:so |really |very |pretty )?(?:good|great|nice|lovely|perfect|amazing|right))\b"
    r"|\b(?:let'?s|can we|could we|shall we|should we|we (?:should|could|can)|wanna|want to|gonna|going to|need to|time to|ready to|must) (?:\w+ ){0,3}(?:drink|toast(?! my)|get (?:\w+ )?%s|be %s)\b|\b(?:get|make) (?:me|us) %s\b"
    r"|\b(?:refill|top (?:me|it|this|us|that) (?:up|off)|fill (?:me|it|this|us|that|my glass|her|er|'er) (?:up|again)|drink more|more to drink|same again|next round|another round|one more round|one for the road|keep (?:them|it|em) coming"
    r"|pour (?:me|us|them|one|some|another|it(?! (?:down|out|away|over|in)))|thirsty|parched|(?:anything|something) to drink|is (?:the|your|that) (?:bar|bottle(?: of \w+)?)(?: still| even)? open)\b" % (_D, _D, _DRUNK, _DRUNK, _DRUNK), re.I)
# about somebody else, or about a drink that is there
TOLD = re.compile(
    r"(?<!\bcan )(?<!\bcould )(?<!\bwould )(?<!\bwill )(?<!\bif )\b(?!you (?:\w+ )?got (?:any|some|more|a|anything|something)\b)(?:you|he|she|they|trip|grace|who) (?:\w+ly |just |both |all |two |always )?(?:wants?|needs?|makes?|made|makin\w*|gets|got|has|had|pours|poured|mixe[sd]|gives|gave|serves?d?|drinks|drank|threw|spilled|gonna|going|want to)\b"
    r"|\byou (?:pour|mix|serve|give|get)\b(?=[^.?!]*\b(?:like|so|too|well|good|great|bad|terrible)\b)|\b(?:stop|quit|without|too (?:much|many)|enough|instead of|threw|throw|spill(?:ed)?|poison(?:ed)?|problem|give (?:him|her|them|it|this|that|us) a shot)\b", re.I)
NO_ICE = re.compile(r"\bno (?:ice|water|lime|lemon|salt|soda|olives?|rush|hurry|rocks)\b", re.I)
JUST_THAT = re.compile(r"^\W*(?:(?:trip|grace|buddy|come|c'mon|just|only|last|little|tiny|quick|hey|oh|ok|okay|yes|yeah|yep|sure|um|a|an|the|some|one|two|1|2|double|triple|large|big|small|cold|strong|red|white|dry|dirty|more|and|or|please|pls|plz|then|now|with|on|ice|rocks|neat|straight|for|me|us|too|also|maybe|again|got|any|your|best|finest|strongest)\W+)*%s"
                       r"(?:\W+(?:trip|grace|buddy|please|pls|plz|thx|thanks|thank you|ty|sour|time|if you (?:have|got) (?:it|one|any|some)|then|now|with|on|the|ice|rocks|neat|straight|up|for|me|us|her|him|lady|ladies|maybe|perhaps|too|also|again|and|tonic|soda|coke|anyone|everyone|%s))*\W*$" % (_D, _D), re.I)
MORE = re.compile(r"^\W*(?:(?:yes|yeah|yep|ok|okay|sure|trip|grace|and|can i (?:get|have)|give me|i want|i'?ll (?:have|take))\W+)*(?:another(?: one)?|one more|some more|more|the same(?: again)?|again|hit me(?: again)?|make it (?:two|a double))(?:\W+(?:please|pls|plz|trip|grace|buddy|then|for me))*\W*$", re.I)
_ASKED = r"(?:(?:a|an|another|one|one more|some|some more|more|the|your|something|anything|any)(?: \w+)? )?(?:%s|another(?: one)?|one|round|refill|to drink)" % _D
# "Would you like some wine?", not "Do you like the wine?": only a real offer makes "yes" an order
OFFERS = re.compile(
    r"^\W*(?:(?:so|well|now|hey|ok|okay|and|but|come on|tell me|trip|grace|buddy|sit down)\W+)*(?:"
    r"(?:(?:do|will|d') ?(?:you|we|anybody|anyone)(?: all| two)? (?:want|need|fancy|have|take)|would (?:you|anybody|anyone) (?:like|care for|want|have|take)|(?:can|could|may|shall|should|will) (?:i|we|he|trip|grace) (?:just |maybe |please )?(?:offer|get|pour|make|fix|mix|bring|fetch|find|tempt) (?:you|us|everybody|everyone)(?: with)?"
    r"|(?:how|what) about|care for|ready for|up for|in the mood for|time for|fancy|want|wanna have|need|you (?:want|need|fancy)|who(?:'s| is)? (?:wants|needs|having|for|ready for|up for)|anybody|anyone(?: for)?) %s(?: of (?:(?:those|these|the|my|our) )?%s)?"
    r"|(?:can|could|may|shall|should) (?:i|we|he|trip) (?:get|bring|pour|fix|find) you (?:something|anything|another|one)|(?:shall|should|can|may) (?:i|we) open (?:a|the|another|that) (?:\w+ )?(?:bottle|%s)|(?:can|could|may|shall|should) (?:i|we|he|trip) (?:top|fill|freshen|refill) (?:you|that|it|your \w+)(?: up| off)?"
    r"|(?:(?:are )?you )?thirsty|(?:another|same again|one more|the usual|refill|another one|another round|some more)|(?:\w+ )?%s(?:(?:,| or|, or| of)? (?:a |some |maybe )?%s)*"
    r"|what (?:can|may|could) (?:i|we|he|trip) (?:get|pour|make|bring|offer|fix) you(?: to drink)?|what(?:'ll| will| shall) (?:it be|you have|you drink)|what are you (?:having|drinking)|what(?:'s| is) your poison|what (?:would|do) you (?:like|want) to drink"
    r")(?:,? (?:and (?:tonic|soda|ice)|with (?:us|me|that|ice)|for you|too|then|instead|first|tonight|now|please|before \w+))*(?:, [\w' ]{2,20})?\?\W*$" % (_ASKED, _D, _D, _D, _D), re.I)
_AYE = r"(?:yes|yeah|yep|yup|ya|yea|sure(?: thing)?|ok|okay|please|absolutely|definitely|of course|why not|go on|go ahead|gladly|i would(?: (?:like|love) (?:to|one|that|it|some))?|i'?d (?:like|love) (?:to|one|that|it|some)|always|fine|one|same|surprise me|whatever(?: you (?:have|like|want|got))?)"
# the yes is all there is: "yes he is lying" answers something else
ACCEPTS = re.compile(r"^\W*(?:(?:oh|hell|trip|grace|well|god|um|hm+)\W+)*%s(?:\W+(?:%s|pls|plz|thanks|thank you|thx|trip|grace|buddy|man|then|again|now|too|also|(?:for|by|with) me|very much|for sure|another|one more|just|a (?:small|big|quick|little|large|double) one"
                     r"|make it (?:a double|two|strong)|that(?:'?d| would) be (?:nice|great|good|lovely|perfect)|that sounds (?:nice|great|good|lovely|perfect)|sounds (?:nice|great|good|lovely|perfect)|if you (?:insist|like|want|must)|with ice|on the rocks|neat))*\W*$" % (_AYE, _AYE), re.I)
# the wish is taken back
_IT = r"(?:it|that|this|one|(?:about )?(?:it|that|(?:the|my|that|a|any) (?:\w+ )?%s))" % _D
WITHDRAWS = re.compile(
    r"^\W*(?:(?:oh|ok|okay|well|actually|um|no|nah|nope|sorry|wait|then|fine|please|just|trip|grace|you know what|on second thought|it'?s (?:ok|okay|fine|all right|alright))\W+)*(?:"
    r"never ?mind(?: (?:%s|then))?|nvm|(?:i'?ll |let'?s |we can )?(?:forget|skip|leave|drop|cancel|scratch)(?: about)? %s|let'?s not(?: (?:drink|have (?:one|any|it|that)|do (?:it|that)))?|i(?: really)? shouldn'?t(?: drink)?|(?:don'?t|do not) (?:bother|worry about it|pour (?:it|me \w+))|no (?:thanks?|thank you|thx|ty|need)|i(?:'?m| am) (?:good|fine|okay|ok|all right|alright)|(?:i(?:'?m| am) )?not thirsty|(?:i'?ll |i think i'?ll |i )?pass|i'?m passing|(?:some |a |just |only )*(?:glass of )?(?:water|coffee|tea|juice|soda)(?: (?:is|will be|would be|'?s) (?:fine|ok|okay|good|enough|great|all right))?|no more"
    r"|(?:i(?:'?ve| have)? )?changed my mind"
    r"|(?:i )?(?:don'?t|do not) (?:want|need|feel like) (?:%s|(?:a|an|any|another|more) (?:\w+ )?%s|to drink|a?ny ?more)|(?:actually|on second thought)\W+no|no (?:more )?%s(?: for me)?|nothing for me"
    r")(?:\W+(?:then|now|please|for me|trip|grace|buddy|man|anyway|thanks|thank you|thx|any ?more|really|tonight|yet|after all|actually|i'?m (?:good|fine|ok|okay|all right|driving)|it'?s (?:ok|okay|fine|late)|no \w+))*\W*$" % (_IT, _IT, _IT, _D, _D), re.I)
# A line that the lists above do not know: then the couple's answer decides. MENTIONS: there is a drink in it. PERHAPS: something else that can mean one.
PLEASE = re.compile(r"\b(?:please|pls|plz)\b", re.I)
MENTIONS = re.compile(r"\b%s\b" % _D, re.I)
PERHAPS = re.compile(r"\b(?:refill|cheers|bartender|thirsty|parched|dry|bar|bottles?|round|pour(?:ed|ing)?|hit me|top[- ]up|top (?:me|it) (?:up|off)|fill (?:me|it) up|another(?=\W*$)|what (?:he|she)(?:'s| is) (?:having|drinking)"
                     r"|manhattans?|negronis?|mojitos?|cosmos?|cosmopolitan|daiquiris?|bloody mary|old fashioned|cognac|brandy|prosecco|bubbly|lager|cider|absinthe|schnapps|cabernet|chardonnay|pinot|riesling|port)\b", re.I)
# talk about drinks: "is this wine french", "I love your bourbon". Then a "sure" says yes to something else
TALKS = re.compile(r"^\W*(?:(?:trip|grace|and|so|but)\W+)*(?:is|isn'?t|was|were|are|does|do|did|has|have|who|whose|why|when|what|how|where)\b|\b(?:like[sd]?|loves?d?|hates?d?|smells?|tastes?|good|great|nice|because|always|every|remember|his|her|their)\b", re.I)
NEGATED = re.compile(r"\b(?:no|not|never|nothing|nobody|dont|cant|wont|didnt|doesnt)\b|n't\b", re.I)

# ---- Grace and Trip: the answer to a wish
SENTENCE = re.compile(r"(?<=[.!?;\u2026\u2014])\s*")
_G = r"(?:%s|round|refill)" % DRINK
IDIOM = re.compile(
    r"\b(?:why (?:not|wouldn'?t)|no (?:problem|worries|sweat|ice|doubt|need|rush|trouble|wonder|kidding|offen[sc]e|olives?|hard feelings|matter)|(?:don'?t|doesn'?t|do not) (?:worry|mind|move|get up|go (?:away|anywhere)|spill|have to|need to ask|drink (?:it|that|them|this) all)"
    r"|(?:can'?t|cannot) (?:believe|say no|let)|won'?t (?:say no|be a (?:second|minute|moment)|take (?:a|long))|never (?:say no|ask)|(?:for|at) once|wouldn'?t (?:say no|dream)|not (?:bad|a problem)|(?:if|as) (?:you|he|she|they) (?:wants?|likes?|insists?|must|says?)"
    r"|(?:don'?t|doesn'?t|haven'?t|hasn'?t|didn'?t|never|still) (?:even )?(?:have|has|had|got|get|gotten) (?:a|an|his|her|your|any|no|one|another)(?: \w+)? %s|(?:without|no) (?:a )?(?:drink|glass) (?:in|yet))\b" % DRINK, re.I)
_OH = r"^\W*(?:(?:oh|well|trip|grace|buddy|honey|sorry|look|ha|um|uh|and|but)\W+)*"
NAY = re.compile(_OH + r"(?:no|nope|nah|never(?=\W*$|[,.!;])|absolutely not|of course not|forget it|nothing doing"
                 r"|not (?:tonight|now|yet|today|here|a chance|a drop|another|one more|one|until|before|unless|while|if|after|for (?:you|him|her)|from me|in (?:my|this|here)|happening|going to happen))\b(?:\W+no\b)*", re.I)
# a whole sentence that is a polite or a short no; "That's enough about my mother." and "There's nothing left to say." are none
SOFT_NO = re.compile(
    _OH + r"(?:i (?:don'?t|do not) think (?:so|(?:that'?s|that is|it'?s|this is|we should|you should|i should)\b[^.?!]*)|i(?:'?d| would) (?:really |much )?(?:rather|prefer)(?: not\b[^.?!]*| if (?:we|you) (?:didn'?t|did not)| to leave it)"
    r"|(?:let'?s|we'?d|you'?d|better|i'?d|probably|maybe|perhaps|certainly|definitely|surely|hell|god|heavens|i'?m afraid|i think|best)(?: better)? (?:not|no)(?: (?:do that|go there|start(?: that)?|push it|overdo it))?|(?:let'?s|i'?d|we'?ll|i'?ll) (?:just )?leave it (?:at that|there)"
    r"|(?:don'?t you think |i think |i guess |i'?d say )?that'?s (?:quite |more than |really )?(?:enough|plenty)|(?:it'?s |that'?s )?out of the question|(?:the answer(?:'s| is)|that'?s(?: still)? a|it'?s(?: still)? a|i said|i'?m saying|still) no|under no circumstances|no chance|nice try|in your dreams|dream on|over my dead body|like hell|fat chance|i (?:refuse|can'?t|cannot|won'?t|couldn'?t)|you (?:don'?t|won'?t) get (?:one|any|it)"
    r"|(?:that'?s |this is )?not (?:a |such a |the |my )?(?:good|great|best|smart|wise)(?: idea| plan| moment| time)?|ask (?:somebody|someone|anybody|him|her) else|please don'?t ask(?: me)?(?: that)?|we don'?t do that|i'?m not in the mood(?: to \w+(?: \w+){0,2})?|you'?re driving(?:, aren'?t you)?)"
    r"(?: (?:any ?more|here|tonight|today|now|for (?:now|you|him|her|today|tonight|one (?:evening|night|day))|in this house|this time|right now))*(?:, (?:sorry|buddy|pal|honey|friend|(?:my|old) friend|\w+))?\W*$", re.I)
_SOLD = r"(?:%s|booze|everything|that|liquor|spirits|gin|beer|drinks|supplies)" % DRINK
GONE = re.compile(
    r"\b(?:out of|run out of|ran out of|finished) (?:the |all the |our )?%s\b|\b(?:there'?s|there is|we have|we'?ve got|i have|i'?ve got|got) (?:nothing|none|no \w+|not a drop)(?: of it)? left\W*$|\b(?:isn'?t|is not|not) (?:any|a drop|much) left\W*$|^\W*(?:nothing|none)(?: is|'s)? left\W*$"
    r"|\b(?:bottles?|cabinet|bar|fridge|shelf)(?:'s| is| are|'re) (?:all |quite |completely |already )?(?:empty|dry|bare)\b|\b(?:we'?re|we are|i'?m) (?:all |fresh |clean |completely )?(?:out|dry)\W*$|\bdone (?:pouring|serving|mixing|playing bartender)\b|\bget nothing (?:from|out of) me\b|\b(?:finished|drank|killed|emptied) the last\b" % _SOLD, re.I)
# nobody can list every polite no: a short answer to the guest with one of these words, and no yes in it, is taken for one until the guest asks again
MAYBE_NO = re.compile(r"\b(?:no|not|none|never|nobody|nothing|cannot|without|skip|pass|early|enough|stopped|like (?:a|your) (?:bartender|waiter)|instead|another time)\b|n't\b|\byou(?:'ve| have) (?:had|drunk)\b", re.I)
NOT_NOW = re.compile(_OH + r"(?:no\W+)?not (?:now|yet|until|before|unless|while|if)\b", re.I)       # a no that ends some time
DENIES = re.compile(
    r"\b(?:had|got|have|drunk|drank) (?:\w+ ){0,2}(?:enough|too (?:much|many)|plenty)\b(?! (?:of|to|time|on|about|with)\b)|\bhad your last\b|\bcut(?:ting)? (?:\w+ )?off\b|\bno more\b|\bbar(?:'s| is) (?:closed|shut)\b|\bnot (?:your|a|the) (?:waiter|bartender|butler|maid|barman)\b"
    r"|\b(?:get|pour|make|help|serve|mix|fix) (?:it |that |one |a drink )?yourself\b|\bhands off\b|(?:\b(?:not|never|nobody|no one|nothing|no|stop|cannot)|n't)\b[^.?!]{0,30}\b(?:%s|pour\w*|drink\w*|serv(?:e|ing)|another|refill)\b"
    r"|\b(?:water|coffee|tea|sober)\b|\bdown the (?:sink|drain)\b" % _G, re.I)
WHEN = re.compile(r"\b(?:when|if|once|until|till|unless|as soon as)\b", re.I)
# "first tell me why", "later", "when you've said sorry", "I'll get you one once you sit down"
FIRST = re.compile(r"^\W*(?:\w+\W+)?first\b(?=\W*$|\W+(?:you|we|he|she|i|tell|say|the truth|an?|answer|explain|apologi[sz]e)\b)|\b(?:first|later)\b\W*$|^\W*(?:maybe |perhaps )?later\b|^\W*(?:when|after|once|as soon as) (?:you|that|this)\b"
                   r"|^(?=[^?]*\b(?:%s|pour|get (?:it|one)|then)\b)[^?]*\b(?:when|once|until|till|unless|as soon as|after|before|if)\b" % _G, re.I)
YES = re.compile(
    r"\b(?:coming (?:right )?up|(?:i'?m |i am |he'?s |trip'?s )?on (?:it|its way|the way)|(?:you got it|you bet|sure(?: thing)?|of course|absolutely|gladly|right away|with pleasure|say no more|my pleasure|same again|why not)(?=\W*$| ?[,.!;:\u2014-]| (?:buddy|pal|one|another|a|an)\b)"
    r"|(?:i'?ll|i will|let me|i'?m (?:going to|gonna)) (?:just |go )?(?!make (?:it|that|this) up\b)(?:get|do|make|pour|fix|bring|mix|grab|top|fill|take care of) (?:it|that|this|one|you|him|her|them|us|another|some))\b(?! not| over\b)", re.I)
BUT_LATER = re.compile(r"\bbut (?:not (?:just |right )?(?:now|yet)|(?:maybe |perhaps )?later)\b", re.I)       # "Sure, but not now."
RIGHT_UP = re.compile(_OH + r"(?:(?:sure(?: thing)?|okay|ok|yes|all right|alright|of course|fine)\W+)*coming right up\b", re.I)          # nobody says that about anything else
BARE = re.compile(_OH + r"(?:you got it|you bet|sure(?: thing)?|of course|absolutely|gladly|with pleasure|my pleasure|why not|right away)\b", re.I)       # a yes to anything: "this wine is great, isn't it"
GETS = re.compile(r"\b(?:you|he|she|they)(?:'ll| will| can| may)? (?:gets?|earned|deserves?|(?<=can )have|(?<=may )have|(?<=will )have|(?<='ll )have) (?:a|one|another|your|his|her|that|the)(?: \w+){0,2} %s\b" % DRINK, re.I)
ONE = re.compile(r"^\W*(?:(?:fine|ok|okay|all right|alright|sure|yes|yeah|well|right|trip|grace|buddy)\W+)*(?:just |only )?(?:one|a|another|the last)(?: (?:more|last|small|fresh|single|quick|real|big|very|good))* %s\b" % DRINK, re.I)
# Says that the guest's drink is there. Only what cannot mean anything else: a lie that is missed does less harm than a true sentence that is replaced.
_THERE = r"(?:(?:on|at|behind) the (?:bar|counter|table)\b|(?:right )?(?:here|there)\b|ready\b|poured\b|served\b|waiting\b|in front of you\b|getting (?:warm|cold)\b)"
_NOW = r"(?:(?:already|right|all|still|just|over|waiting|standing|sitting) )*"
_YOURS = r"\byour (?:\w+ )?%s" % _D
HERE = re.compile(r"(?:^|[,;:\u2014-] ?)(?:here you (?:go|are)|here it is)(?:, \w+(?: \w+)?)?\W*$", re.I)
VOILA = re.compile(r"(?:^|[,;:\u2014-] ?)there you go(?:, \w+)?\W*$", re.I)       # "There you go." also means "you see": only with a drink in the line
STANDS = re.compile(r"%s(?:'s| is| stands| sits| waits)? %s%s|\bhere(?:'s| is) %s|\b(?:here|there)(?:'s| is) (?:a|the|one|another) (?:\w+ )?%s\b[^.?!]{0,30}\bfor you\b" % (_YOURS, _NOW, _THERE, _YOURS, _D), re.I)
ON_BAR = re.compile(r"^\W*(?:it|(?:the |one |a )?drink)(?:'s| is) %s(?:on|at|behind) the (?:bar|counter|table)(?:, \w+(?: \w+){0,2})?\W*$" % _NOW, re.I)     # only an answer to a wish
GAVE = re.compile(r"\b(?:i|he|she|we|trip|grace)(?:'ve|'s| have| has)?(?: just| already)? (?:(?:poured|mixed) you (?:\w+ ){0,2}one\b(?=\W*$|,)|(?:poured|made|mixed|fixed|brought|got) you (?:one\b(?=\W*$|,)|(?:a|an|another|the|some|your) (?:\w+ )?%s)|(?:left|put|set|poured|made|mixed|fixed|brought|refilled|filled) %s)" % (_D, _YOURS), re.I)
LONG_AGO = re.compile(r"\b(?:nights?|once|when|if|years?|last|yesterday|used to|always|never|every|wedding|college|remember|party|back then|where)\b", re.I)
HANGS_ON_IT = re.compile(r"\b(?:it|that|this|them|drink|glass|sip|enjoy|go on|go ahead|take|here|there|cheers|help yourself|reach)\b", re.I)
NOW = {     # what is said instead: then it is true, because he goes in that moment
    ("trip", True): ("I'll get you one right now.", "Give me a second, I'll make you one.", "Let me pour you a fresh one.", "One drink, coming right up."),
    ("trip", False): ("Give me a second, it's coming.", "Almost. I'm still pouring.", "Hold on, I'm still making yours."),
    ("grace", True): ("Trip, get %s a drink.", "Trip, would you pour %s a drink?", "Trip, make %s a drink, please."),
    ("grace", False): ("Trip is still making it.", "It's coming. Trip is still pouring.")}

# ---- Grace and Trip: the answer to "come along". Only a clear yes makes somebody walk
PLACE = r"(?:kitchen|couch|sofa|bar|window|view|paintings?|pictures?|photograph)"
COMES = re.compile(r"\b(?:i'?m|i am) (?:right |just )?(?:coming\b(?! (?:back|home|from|with you|to (?:that|it|the point)))|behind you\b|on my way\b)|(?:^|[,.!;] ?)right behind you\b|(?:^|[,.!;] ?)(?:after you|you first)(?=\s*(?:$|[,.!;]))|\blead the way\b"
                   r"|\bi'?ll (?:come(?! (?:back|later|to|home|when|if))|follow you|join you)\b|^\W*coming\b", re.I)
STAYS = re.compile(r"\b(?:i'?m|i am|we'?re) (?:not|staying|sitting|busy|(?:too |so )?tired|(?:fine|good|comfortable|all right) (?:right )?(?:here|where))\b|\b(?:i|we) (?:won'?t|can'?t(?! (?:wait|believe|say no))|cannot|don'?t|would rather|have nothing)\b|\bi'?d (?:rather|have to)\b"
                   r"|\b(?:nobody|no one)(?: is|'s)? go(?:es|ing)\b|\bstay(?:s|ing)? (?:here|right|where|put)\b|\bnot (?:with|alone|now|yet|tonight|in|on|until|before|for)\b|\b(?:in a|give me a) (?:minute|second|moment)\b|\blater\b|\bforget it\b|\bno way\b"
                   r"|\blet'?s not\b|\bwithout me\b|\b(?:leave|let) (?:me|us|go)\b|\blet go\b|\bby (?:yourself|yourselves)\b|\bon your own\b|\bgo (?:then|alone|without|away|yourself)\b|\byou (?:two |both )?go\b|\b(?:then|just) go\b|^\W*go\W*$|\bcan wait\b|\bfirst\b"
                   r"|\b(?:right|it|me|that|talk|sit|down|us|come) here\b|\b(?:(?<!out of )here|no)\W*$|\bstop\b|\byourself\W*$|\bwhatever you say\b|\bif only\b", re.I)
_NAME = r"(?:,? (?-i:[A-Z])\w+)?"
_SO = r"(?:(?:fine|okay|ok|sure|yes|yeah|yep|well|oh|all right|alright|then|why not|and|trip|grace)\b[,\s]*)*"
AGREES = re.compile(
    r"^\W*%s(?:fine|okay|ok|sure(?! (?:you|he|she|it))|yes|yeah|yep|all right|alright|gladly|with pleasure|of course(?! (?:you|he|she|it|not))|by all means|absolutely|why not|good idea|(?:you'?re|he'?s|she'?s) right|if you (?:insist|must|like)|then come|come(?: on| along)?(?: then)?(?: with me)?|let'?s(?: go)?|lead on|this way"
    r"|follow me|show me|i'?d (?:love|like) (?:to|that)|i thought you'?d never ask)(?: then| with me)?%s(?:\W*$|,? (?:but|and(?! then)|if you|let'?s(?! not)|come(?! here)|go ahead|lead|only|just|for|anything|away|before|while|quick|please|we'?ll|i(?:'ll|'m| need| want| could)|trip|grace|this way|let us)\b)"
    r"|^\W*to the %s\b|\bwe(?:'re| are) (?:just )?going to the %s\b" % (_SO, _NAME, PLACE, PLACE), re.I)
TO_IT = re.compile(r"^\W*(?:to )?(?:the )?%s[,.!]? (?:then|now)\b" % PLACE, re.I)
BACK = re.compile(r"\b(?:i'?m|we'?re) back\b|\bhere i am\b", re.I)

SAYS_YES = re.compile(_OH + r"(?:yes|yeah|fine|ok|okay|all right|alright|sure|good idea|gladly|of course)\b(?!\W+(?:i|he|she|they|you) )", re.I)


def straight(text):
    """With I'll instead of I\u2019ll."""
    return text.replace("\u2019", "'").replace("\u2018", "'")


def sentences(text):
    return [x for x in SENTENCE.split(straight(text)) if x.strip()]


def clauses(text):
    out = []
    for part in STOP.split(straight(text)):
        glue = False
        for c in (x for x in CLAUSE.split(part) if x.strip()):
            if glue and HANGS.search(out[-1]):
                out[-1] += c
            else:
                out.append(c)
            glue = True
    return out


def _grants(s):
    """One sentence says yes to a drink."""
    rest = NAY.sub("", IDIOM.sub(" ", s))       # "No, no, sit, I'll pour you one."
    if DENIES.search(rest) or WHEN.search(rest) or BUT_LATER.search(rest) or s.rstrip().endswith("?") and not YES.search(s):
        return False
    return bool(PROMISE.search(rest) or ON_THE_WAY.search(rest) or YES.search(s) and not NAY.search(s) or GETS.search(rest) or ONE.search(rest))


def _denies(s, to="guest"):
    x = IDIOM.sub(" ", s)
    return not _grants(s) and bool(DENIES.search(x) or GONE.search(s) or BUT_LATER.search(s) or to == "guest" and (NAY.search(x) or SOFT_NO.search(s)))


def refuses(text):
    """The answer to a wish for a drink is no. "No. ... Fine, one drink." is a yes."""
    parts = sentences(text)
    return any(_denies(s) for s in parts) and not any(_grants(s) for s in parts)


def verdict(said, asks=1):
    """The couple's answer to a wish for a drink. said: [(who, text, to)]; a plain "no" to each other is about something else. 1 yes, -1 no, 0 nobody said anything about it, None not now: the wish stays open ("first tell me ..." only counts once).
    He is the one who pours, so his word counts more than hers."""
    for who in ("trip", "grace"):
        own = [(s, (x[2:] or ("guest",))[0]) for x in said if x[0] == who for s in sentences(x[1])]
        if any(_grants(s) for s, _ in own):
            return 1
        if any(_denies(s, to) for s, to in own):
            return None if any(NOT_NOW.search(s) or BUT_LATER.search(s) for s, _ in own) else -1
    return None if asks <= 1 and any(FIRST.search(IDIOM.sub(" ", s)) for x in said for s in sentences(x[1])) else 0


def doubtful(said):
    """verdict() found neither yes nor no, but it sounds like a no."""
    if any(SAYS_YES.search(s) for x in said for s in sentences(x[1])):
        return False
    return any(to == "guest" and len(s.split()) <= 8 and MAYBE_NO.search(IDIOM.sub(" ", s)) for x in said for to in ((x[2:] or ("guest",))[0],) for s in sentences(x[1]))


def goes_along(text):
    """The guest wants somebody to go somewhere with them, and this is the answer: True yes, False no, None nothing clear."""
    parts = sentences(text)
    if any(COMES.search(s) for s in parts):
        return True
    if any(NAY.search(s) or STAYS.search(s) for s in parts):
        return False
    return TO_IT.search(straight(text)) is not None or any(AGREES.search(s) for s in parts if not s.rstrip().endswith("?")) or None


class Stage:
    """Physical facts, updated from the game's events and from the actions we send."""

    def __init__(self, now, rng=None):
        self.now = now                  # clock function
        self.rng = rng or random.Random()
        self.name, self.gender = "", ""
        self.t_enter = None
        self.zone, self.near = "outside", "none"
        self.rooms = {"grace": None, "trip": None}      # the zones of the other two, as the game reports them; None = it does not
        self.waits = {"grace": -1e9, "trip": -1e9}      # went to the kitchen because the guest wanted it: waits there for the guest until then
        self.held = None                # object the guest holds (readable name)
        self.held_key = None
        self.held_at = -99.0
        self.glass = {"guest": False, "trip": False, "grace": False}
        self.reported = False           # the game sends `glasses` events
        self.asked_drink = -1e9     # when the guest last asked for one
        self.asks = 0               # how often they asked and got nothing
        self.wish = None            # when they asked, as long as nobody poured one or said no
        self.doubt = False          # the answer sounded like a no: nobody goes by himself, until they ask again or somebody says yes
        self.hint = None            # (when, how much) the guest's last line can have been a wish: 2 any yes makes it one, 1 only "I'll get you one", 0 only the action make_drinks
        self.owed = None            # the wish that is being poured: it opens again when that fails
        self.order = None           # last sign of life of a drink that is on its way (first one or refill)
        self.had = False            # the guest held a glass when Trip went
        self.filled = -1e9          # when the guest last got a full glass
        self.on_bar = False         # the guest's new glass stands on the bar, not taken
        self.offered_at = -1e9      # Trip holds it out
        self.question_at = -1e9     # one of them asked the guest whether they want a drink
        self.given = False          # the guest's glass came from Trip, they did not just pick it up again
        self.told = False           # the script says that this drink has arrived
        self.drink_talk = -1e9      # when drinks were last the subject
        self.phone_by = ""          # who went to the phone
        self.mixing = None              # time Trip started
        self.served = 0                 # times glasses appeared
        self.got_at = -1e9          # when somebody last got a glass
        self.sips = {"grace": 0, "trip": 0}
        self.place = {"grace": (None, 0.0), "trip": (None, 0.0)}      # (verb, until)
        self.moved = {"grace": -99.0, "trip": -99.0}
        self.phone = None               # None | ("ringing", t) | ("machine", t) | ("guest", t)
        self.last = []                  # (who, verb) of the last actions
        self.flow = []                  # did the last lines carry an action?

    # -- events ---------------------------------------------------------------------------------------------------
    def position(self, zone=None, near=None, grace=None, trip=None):
        """Where the three of them are, as the game sees it."""
        self.zone, self.near = str(zone or self.zone), str(near or self.near)
        self.rooms = {"grace": grace or self.rooms["grace"], "trip": trip or self.rooms["trip"]}
        if self.zone == "kitchen":
            self.waits = {"grace": -1e9, "trip": -1e9}

    def glasses(self, guest, trip, grace):
        new = {"guest": bool(guest), "trip": bool(trip), "grace": bool(grace)}
        got = [k for k in new if new[k] and not self.glass[k]]
        self.reported = True
        self.given = "guest" in got and (self.order is not None or not self.served or self.now() - self.filled < 6)
        self.glass = new
        if got:
            self.served += 1
            self.got_at = self.now()
            if self.order is not None:
                self.order = self.now()
        if self.given:
            self.fill()
        if new["guest"]:
            self.on_bar = False
        if new["guest"] or (new["trip"] and new["grace"]):
            self.mixing = None
        return got

    def tick(self):
        """Without a report from the game: assume the drinks were served, or never came."""
        for who, z in self.rooms.items():       # a walk to the kitchen or back that never happened
            if z and self.now() - self.moved[who] > 20 and (z == "kitchen") != self.in_kitchen(who):
                self.place[who] = ("go_kitchen" if z == "kitchen" else None, 0.0)
        if self.mixing is not None:
            t = self.now() - self.mixing
            if not self.reported and t > MIX:
                self.glass = {"guest": True, "trip": True, "grace": True}
                self.fill()
                self.served += 1
            elif t > NO_SHOW:
                self.mixing = None
        elif self.order is not None and self.now() - self.order > (BAR if self.reported else 40.0):
            if self.reported:
                self.order = self.owed = None
            else:
                self.fill()
        if self.phone and self.now() - self.phone[1] > 120:
            self.phone = None

    def is_mixing(self):
        """A drink is on its way: he pours it or carries it."""
        self.tick()
        return self.mixing is not None or self.order is not None

    def fill(self):
        """The guest has got what they asked for: one wish, one drink."""
        self.mixing = self.order = self.wish = self.owed = None
        self.asks, self.filled, self.on_bar = 0, self.now(), False
        if self.place["trip"][0] == "go_bar":
            self.place["trip"] = (None, 0.0)

    def asked(self, again=False):
        """The guest wants a drink. again: the second half of the same sentence."""
        self.asked_drink = self.drink_talk = self.now()
        self.doubt, self.hint = False, None
        if not again:
            self.asks += 1
        if self.is_mixing():
            self.owed = self.now()          # it is on its way: the same drink
        else:
            self.wish = self.now()

    def wishing(self):
        """The guest asked for a drink; nobody has poured one, and nobody has said no."""
        return self.wish is not None and self.now() - self.wish < THIRST

    def unserved(self):
        """They asked a short while ago and got nothing, perhaps a no."""
        return self.asked_drink > self.filled and self.now() - self.asked_drink < THIRST

    def said(self, text):
        """The guest's line is no wish that we know. It still may be one ("whiskey sour thx"): for a moment it is for the couple to say."""
        t = NO_ICE.sub(" ", straight(text))
        self.hint = None
        if not t.strip() or NO_DRINK.search(t) or WITHDRAWS.search(t) or re.search(r"^\W*(?:no|nope|nah)\b|\bno more\b", t, re.I):
            return
        drink = MENTIONS.search(t)
        self.hint = (self.now(), 2 if drink and len(t.split()) <= 9 and not (TALKS.search(t) or TOLD.search(t) or NEGATED.search(t)) else 1 if drink or PERHAPS.search(t) or MORE.search(t) else 0)

    def hinting(self, much=1):
        return self.hint is not None and self.hint[1] >= much and self.now() - self.hint[0] < HINT

    def refused(self):
        self.wish = self.hint = None

    def withdraws(self, text):
        """"Never mind", "no thanks then": the guest does not want it any more."""
        return (self.wishing() or self.unserved()) and bool(WITHDRAWS.search(straight(text)))

    def withdrawn(self):
        self.wish = self.owed = self.hint = None
        self.asks, self.asked_drink = 0, -1e9

    def failed(self):
        """The game could not do it: nothing was poured."""
        self.mixing = self.order = None
        self.wish, self.owed = self.owed or self.wish, None

    def offer(self):
        self.offered_at = self.now()
        if self.order is not None:
            self.order = self.now()

    def any_glass(self):
        return any(self.glass.values())

    def dry(self):
        """Nobody has a drink and none is being made."""
        return not self.any_glass() and not self.is_mixing()

    def another_round(self):
        """There are drinks, and the guest can have another: the same glass again, or one from the bar if theirs was never taken or is gone."""
        if not self.any_glass() or self.is_mixing():
            return False
        return self.glass["guest"] or self.now() - self.got_at > 25          # Trip may still be on his way with the first one

    def pour_verb(self):
        """The action that pours a drink now, or None: he is already on it."""
        return "make_drinks" if self.dry() else "refill" if self.another_round() else None

    def thirsty(self):
        """There is somebody to pour for: the guest asked, holds no glass, or has had the last one for a while."""
        return self.unserved() or self.hinting() or not self.glass["guest"] or self.now() - self.filled > 90

    def on_the_way(self, text):
        """The line promises drinks that do not exist yet. Whoever says it: the game lets Trip make them."""
        t = straight(text)
        return any((PROMISE.search(s) or ON_THE_WAY.search(s)) and _grants(s) for s in sentences(t)) and (
            self.dry() or self.another_round() and (not self.glass["guest"] or self.unserved() or self.hinting() or bool(AGAIN.search(t))))

    def pours(self, who, text, do="-"):
        """This line means that a drink is made now, whatever action the writer chose -> the action that really does it, or None.
        go_bar alone only walks: with a wish in the room, or when he says that he makes one, he goes there to pour."""
        verb = self.pour_verb()
        if verb is None or refuses(text):
            return None
        if do in POURS and (self.thirsty() or self.hinting(0) and self.now() - self.filled > 40) or self.on_the_way(text) or self.wishing() and (do == "go_bar" or any(_grants(s) for s in sentences(text))):
            return verb
        if self.hinting() and any(_grants(s) and (self.hinting(2) or not BARE.search(s)) for s in sentences(text)):
            return verb
        if self.hinting(0) and self.now() - self.filled > 40 and any(RIGHT_UP.search(s) for s in sentences(text)):
            return verb
        if who == "trip" and do == "go_bar" and (self.now() - self.filled > 40 and self.promised(text) or self.hinting(2)):
            return verb
        return None

    def promised(self, text):
        return bool(DRINKS.search(text)) and any(_grants(s) for s in sentences(text))

    def heard(self, to, text):
        """A line of the couple begins."""
        if DRINKS.search(text):
            self.drink_talk = self.now()
        if to == "guest" and any(OFFERS.search(s) for s in sentences(text)):
            self.question_at = self.now()

    def wants_drink(self, text):
        """The guest asks for a drink, in so many words or because it was just talked about. Before the first round every mention counts;
        later only a wish: nobody goes to the bar because somebody liked the wine."""
        early, recent = not self.served and self.dry(), self.now() - self.drink_talk < 60
        if WITHDRAWS.search(straight(text)):
            return False
        text = NO_ICE.sub(" ", straight(text))
        if self.now() - self.question_at < 30 and ACCEPTS.search(straight(text)):
            return True
        for c in clauses(text):
            if LACKS.search(c):
                return True
            if NO_DRINK.search(c):
                continue
            c = NOT_NO.sub(" i want ", c)
            if NEGATED.search(c):
                continue
            if early and (WANTS_DRINK.search(c) or recent and GO_ON.search(c)):
                return True
            if not TOLD.search(c) and (MENTIONS.search(c) and PLEASE.search(c) or ASKS.search(c) or JUST_THAT.search(c) or recent and MORE.search(c)):
                return True
        return False

    def at(self, who):
        v, until = self.place[who]
        if v in ("go_kitchen", "storm_kitchen"):
            return v
        return v if v and self.now() < until else None

    def in_kitchen(self, who):
        return self.at(who) in ("go_kitchen", "storm_kitchen")

    def apart(self, who):
        """In the kitchen, and the guest is not."""
        return self.in_kitchen(who) and self.zone != "kitchen"

    def room(self, who):
        """The zone somebody is in, or on the way to."""
        z = self.rooms[who]
        return "kitchen" if self.in_kitchen(who) else "living" if z in (None, "kitchen") else z

    def can_go(self, who, verb):
        """The guest asks for it: then it does not matter how short ago they moved."""
        if who == "trip" and self.is_mixing() or self.apart(who) and verb != "approach_player":
            return False
        return self.at(who) != verb and not (self.in_kitchen(who) and verb in ("go_kitchen", "storm_kitchen"))

    def along(self, who, verb):
        """Goes where the guest wants to be with them, and stays there until the guest has come too."""
        if verb == "go_kitchen" and self.zone != "kitchen":
            self.waits[who] = self.now() + 40
        return verb

    def did(self, who, verb):
        """An action was sent."""
        if verb == "-":
            return
        t = self.now()
        self.last = (self.last + [(who, verb)])[-10:]
        if verb in PLACES:
            self.place[who] = (verb, t + STAY)
            self.moved[who] = t
        elif verb in ("approach_player", "approach_spouse", "come_back"):
            self.place[who] = (None, 0.0)
            self.moved[who] = t
        elif verb in POURS:
            self.mixing = t if verb == "make_drinks" else None
            self.order, self.had, self.on_bar, self.told = t, self.glass["guest"], False, False
            self.owed, self.wish, self.hint = self.wish, None, None
            self.place["trip"] = ("go_bar", t + (MIX if verb == "make_drinks" else 9))
            self.moved["trip"] = t
        elif verb == "sip":
            self.sips[who] += 1

    def undo(self, who, verb):
        """The line was cut before its action began."""
        if verb in POURS:
            self.failed()
        if verb in PLACES or verb in POURS:
            self.place["trip" if verb in POURS else who] = (None, 0.0)
        elif verb == "come_back" and self.rooms[who] in (None, "kitchen"):
            self.place[who] = ("go_kitchen", 0.0)

    # -- bodies ---------------------------------------------------------------------------------------------------
    def verbs(self, who, tension=3.0):
        """Actions that make sense now, freshest first. Without '-'."""
        if who == "trip" and self.is_mixing():
            return []
        recent = [v for w, v in self.last[-7:] if w == who] + [v for w, v in self.last[-2:]]
        if self.in_kitchen(who):
            return ["come_back"] if self.zone != "kitchen" else [v for v in GESTURES + ("turn_away", "face_player") if v not in recent]
        out = [v for v in GESTURES + MOVES if v not in recent]
        if self.now() - self.moved[who] > 24:
            here = self.at(who)
            busy = self.at(OTHER[who])
            out += [v for v in ("go_bar", "go_window", "go_couch", "go_italy_picture", "go_wedding_picture", "go_paintings", "go_kitchen")
                    if v != here and v != busy and v not in recent]
            if tension >= 6.5 and not self.in_kitchen(OTHER[who]):
                out.append("storm_kitchen")
        if self.in_kitchen(OTHER[who]):
            out = [v for v in out if v not in ("go_kitchen", "approach_spouse", "face_spouse")]
        if self.glass[who] and self.sips[who] < 8 and "sip" not in recent:
            out.append("sip")
        if tension >= 7.5:
            out.append("cry")
        return out

    def wander(self, who):
        """A place this character could drift to now, or None."""
        ok = [v for v in self.verbs(who) if v in PLACES and v not in ("go_kitchen", "storm_kitchen")]
        return self.rng.choice(ok) if ok else None

    def body(self, line, text, do, tension):
        """Final action of a line: repairs what cannot be, adds what is obvious. -> (verb, look_at object or None)"""
        who, to = line.who, line.to
        text = straight(text)
        low = text.lower()
        obj = next((o for rx, o in LOOK if rx.search(text)), None)
        ok = self.verbs(who, tension)
        verb = self.pours(who, text, do)
        if who == "trip":
            if self.is_mixing():
                return "-", None
            if verb:
                return verb, None       # also out of the kitchen
        if self.apart(who):
            if do == "come_back" or BACK.search(text):      # does not wait any longer
                self.waits[who] = -1e9
            return "-" if self.now() < self.waits[who] else "come_back", None
        if self.in_kitchen(who):        # with the guest: nobody walks out on them, unless the line really leads somewhere else
            verb = None
            if do not in GESTURES + ("turn_away", "face_player", "sip", "cry") and (do not in PLACES or do in ("go_kitchen", "storm_kitchen")):
                do = "-"
        elif to == "guest" and do not in PLACES and COMES.search(text) and (self.zone == "kitchen" or re.search(r"\bkitchen\b", low)):
            return self.along(who, "go_kitchen"), None      # says that they are coming
        if verb and do in ("-", "make_drinks", "refill") + GESTURES:
            return "go_bar", None       # she goes along; Trip does the mixing (scene.py)
        if do in POURS or do == "go_bar" and (self.unserved() and refuses(text) or who == "trip" and self.promised(text)):      # he said no, or they have just got one: he stays where he is
            do = "-"
        if do == "come_back":
            do = "face_player"
        if do == "sip" and not self.glass[who]:
            do = "-"
        if do == "-" and KITCHEN.search(text) and "go_kitchen" in ok:
            do = "go_kitchen"
        if do != "-":
            self.flow = (self.flow + [1])[-8:]
            return do, obj if do in ("point", "suggest", "shrug", "-") else None
        # nothing chosen: two lines in three may stay still, but not the obvious ones
        density = sum(self.flow[-6:]) / 6.0 if len(self.flow) >= 6 else 0.3
        m, s = line.mood, line.strength
        hot = m in ("angry", "impatient")
        cand = []
        if to == OTHER[who] and "?" in text:
            cand.append(("face_spouse", 0.75))
        if re.search(r"\b(?:look at (?:this|that|it|her|him)|see that|this one|that one|over there|right there)\b", low):
            cand.append(("point", 0.9))
        if re.search(r"\b(?:sit down|sit|have a seat|make yourself|come in|come on in)\b", low):
            cand.append(("suggest", 0.8))
        if re.search(r"\b(?:i (?:didn'?t|never|did not|wasn'?t)|that'?s not (?:true|fair|what)|not my fault|what'?s that supposed)\b", low):
            cand.append(("cross_arms" if s < 2 else "hands_on_hips", 0.7))
        if re.search(r"\b(?:please|come on|i'?m begging|for once)\b", low):
            cand.append(("plead", 0.6))
        if re.search(r"\b(?:whatever|never ?mind|forget it|fine\.|drop it|not now|enough)\b", low):
            cand.append(("dismiss", 0.7))
        if re.search(r"\b(?:i don'?t know|who knows|no idea|maybe|apparently|i guess)\b", low):
            cand.append(("shrug", 0.6))
        if m == "hurt" and s >= 2:
            cand.append(("turn_away", 0.6))
        if hot and s >= 2:
            cand.append(("point" if to == OTHER[who] else "hands_on_hips", 0.6))
        if hot and s == 1:
            cand.append(("cross_arms", 0.35))
        if m == "anxious" and s >= 1:
            cand.append(("clear_throat" if who == "trip" else "think", 0.3))
        if m == "happy" and s >= 2 and to == "guest":
            cand.append(("open_arms", 0.45))
        if to == OTHER[who]:
            cand.append(("face_spouse", 0.3))
        for v, p in cand:
            if v in ok and self.rng.random() < p * (1.25 if density < 0.34 else 0.5 if density > 0.6 else 1.0):
                do = v
                break
        self.flow = (self.flow + [0 if do == "-" else 1])[-8:]
        return do, obj

    def look(self, line, do):
        """Where the eyes go at the start of the line."""
        if line.to == "nobody":
            return "down" if line.mood == "hurt" else "away"
        if line.mood == "hurt" and line.strength >= 2 and self.rng.random() < 0.5:
            return "down"
        if do == "turn_away":
            return "away"
        return {"guest": "player"}.get(line.to, line.to)

    # -- text -----------------------------------------------------------------------------------------------------
    def untrue(self, s, text=""):
        """This sentence (of text) says that the guest's drink is there, and it is not."""
        waits = self.wishing() or self.is_mixing()
        if self.now() - self.offered_at < 40 or self.on_bar or not waits and (self.glass["guest"] or self.filled > 0):       # they have one, or had one: it stands somewhere
            return False
        if s.rstrip().endswith("?") or LONG_AGO.search(s):
            return False
        return bool(STANDS.search(s) or GAVE.search(s) or waits and (HERE.search(s) or ON_BAR.search(s) and (text.startswith(s) or re.search(_D, text, re.I)) or VOILA.search(s) and re.search(_D, text, re.I)))

    def honest(self, who, text, name="", to="guest"):
        """Nobody tells the guest that a drink is there when none was made. The sentence becomes a promise, and with it Trip goes and makes it (pours());
        what hangs on the old one ("Go on, take it.") goes with it."""
        self.tick()
        parts = sentences(text) if to == "guest" else []
        bad = next((i for i, s in enumerate(parts) if self.untrue(s, text)), None)
        can = self.pour_verb() is not None
        if bad is None or not can and not self.is_mixing():
            return text
        new = self.rng.choice(NOW[who, can])
        after = [s for s in parts[bad + 1:] if len(s.split()) > 2 and not HANGS_ON_IT.search(s) and not self.untrue(s, text)]
        return " ".join(x.strip() for x in parts[:bad] + [new % (name or "our guest") if "%s" in new else new] + after)

    def false_claim(self, text):
        """The line talks about a drink nobody has."""
        self.tick()
        text = straight(text)
        return not self.any_glass() and not self.served and bool(CLAIM.search(text)) and not PROMISE.search(text) and not ON_THE_WAY.search(text)


# ------------------------------------------------------------------------------------------------------------- period
MODERN = [(r"\b(?:smart ?phones?|i ?phones?|androids?)\b", "cell phone"), (r"\btext(?:ed)? me on (?:whatsapp|signal|messenger)\b", "called me"),
          (r"\b(?:whatsapp|facetime|messenger|slack|discord)\b", "the phone"), (r"\b(?:instagram|facebook|tik ?tok|snapchat|twitter|linkedin|social media|reddit)\b", "the papers"),
          (r"\b(?:netflix|hulu|spotify|streaming(?: service)?|youtube)\b", "cable"), (r"\bpodcasts?\b", "radio show"), (r"\bubers?\b", "cab"), (r"\bairbnbs?\b", "hotel"),
          (r"\bzoom (?:call|meeting)s?\b", "conference call"), (r"\bselfies?\b", "picture"), (r"\bemojis?\b", "exclamation marks"), (r"\b(?<!-)apps\b", "programs"), (r"\bapp\b", "program"),
          (r"\bwi-?fi\b", "cable"), (r"\b(?:hash ?tags?|influencers?)\b", "magazines"), (r"\bgoing viral\b", "getting around"), (r"\bwent viral\b", "got around"),
          (r"\b(?:covid|the pandemic|lockdown)\b", "the blackout"), (r"\b(?:tesla|cybertruck)\b", "Lexus"), (r"\balexa\b", "the radio"), (r"\bcrypto|bitcoin\b", "tech stocks"),
          (r"\bghosted\b", "stopped calling"), (r"\btinder\b", "the personals"), (r"\bdoordash|uber eats\b", "takeout")]
MODERN = [(re.compile(a, re.I), b) for a, b in MODERN]
YEARS = re.compile(r"\b20(0[6-9]|[1-9]\d)\b")


def no_buddy(text, name=""):
    """Trip's 'buddy' is for men."""
    t = re.sub(r",\s*(?:buddy|my man|man|pal|dude|bro)(?=[,.!?\u2014\u2026]|\s*$)", "", text, flags=re.I)
    t = re.sub(r"^(?:buddy|my man|pal|dude|bro)([,!.?\u2014])", lambda m: (name or "Hey") + m.group(1), t, flags=re.I)
    t = re.sub(r"(?<=[.!?\u2014] )(?:buddy|pal|dude|bro)(?=[,.!?\u2014])", name or "hey", t, flags=re.I)
    return t.strip() or text


def fix_period(text, guest_said="", rng=random):
    """No year after 2005 and nothing that did not exist, unless the guest brought the word up."""
    g = guest_said.lower()

    def year(m):
        if m.group(0) in g:
            return m.group(0)
        before = text[max(0, m.start() - 12):m.start()].lower()
        return str(rng.choice((1996, 1997, 1998, 1999)) if re.search(r"since|from|in|of|back", before) else YEAR)
    out = YEARS.sub(year, text)
    for rx, repl in MODERN:
        m = rx.search(out)
        if m and m.group(0).lower() not in g:
            out = rx.sub(repl, out)
            out = re.sub(r"\b(an?|the|your|my|his|her) (a|the) ", r"\2 ", out)
    return out
