#!/usr/bin/env python3
"""Build the H3-Image redo file for the stills that failed rubric pass v1 (12-16).

  python tsl/h3/redo_rubric.py OUT.json

Base prompts: config/h3/vaikunta_h3_image_shots_retry1.json for the ids that the retry pass produced,
otherwise config/h3/vaikunta_h3_image_shots_nostyle.json.

Root causes found in the rubric pass, and the fix applied here:
  * Extra hands: every sheet description fixed a hand pose (Vishnu's four hand-holds, Ambarisha's joined palms,
    Durvasa's staff + pot, Andal's parrot + garland). A scene that adds an action gave a 5th / 3rd hand.
    -> identity-only descriptions (IDENT) with "exactly N arms", and the scene's HANDS line says what each hand does.
  * Invented leads in empty scenes, and lamps everywhere: the shared style ended with "Warm oil-lamp light" and
    "The characters are the clear focus". -> empty scenes drop the character sentence and say no people;
    the light line becomes "Warm golden light".
  * Sleeping Vishnu drawn awake or seated -> SLEEP line.
  * Crowns on Madhu / Mura, doubles of Ambarisha -> the reference is dropped (described in words) / "exactly one".
"""
import json, re, sys

IDENT = {
 "vishnu": "Lord Vishnu, a serene youthful god with EXACTLY FOUR ARMS (two on each side, no more), skin the deep vivid indigo-blue of a monsoon cloud, tall gold kireeta crown, white and red U-shaped namam on the forehead, gold necklaces, armlets and earrings, yellow silk pitambara dhoti.",
 "ekadasi": "Ekadasi Devi, a radiant young warrior goddess with warm golden skin and EXACTLY EIGHT ARMS (four on each side, no more), gold crown, crimson silk saree with gold border, calm fierce eyes, a ring of flames behind her.",
 "mura": "The asura Mura, a hulking monstrous demon with exactly two arms, rough charcoal-black stone skin, bulging red eyes, long curved tusks and bared fangs, two thick ram horns on a completely bald bare scalp with no crown, no helmet and no headwear of any kind, wild matted black hair at the back, heavy pot belly, skull necklace, tiger-skin loincloth.",
 "madhu": "The asura Madhu, a tall lean sinewy demon with exactly two arms, charcoal-black stone skin, a long pointed black beard, bulging red eyes, tusks, two curved horns on a completely bald bare scalp with no crown, no helmet and no headwear of any kind, bone ornaments.",
 "kaitabha": "The asura Kaitabha, a short broad pot-bellied demon with exactly two arms, dark red-brown stone skin, no beard, a wide fanged grin, bulging yellow eyes, one thick horn in the middle of a bald bare scalp with no crown, bone ornaments.",
 "ambarisha": "King Ambarisha, a gentle devout middle-aged Tamil king with exactly two arms, warm brown skin, a neat black moustache, white and red namam on the forehead, a simple gold crown, tulsi bead necklace over gold ornaments, white silk veshti with gold border, a calm humble face.",
 "durvasa": "The sage Durvasa, a very old gaunt hermit with exactly two arms, pale wheat-brown skin smeared with white ash, three horizontal white ash lines on his forehead, a long white beard, grey matted hair coiled high in a topknot, sunken cheeks, bony bare chest with sacred thread and rudraksha beads, ochre loincloth.",
 "papa": "Papa Purusha, the personified spirit of sin: a hunched man-shaped figure with exactly two arms, made of thick dark smoke and soot, glowing ember-red eyes, a sly frightened face, cracked charcoal skin with faint red embers underneath, thin clawed hands, bare bald head with no crown, ragged black loincloth.",
 "indra": "Indra, king of the devas, a handsome mature god with exactly two arms, shining golden skin, a tall jewelled gold crown, jewelled armour.",
 "brahma": "Lord Brahma, an elderly creator god with golden skin, FOUR bearded faces each with a gold crown, EXACTLY FOUR ARMS (no more), white and saffron silk.",
 "shiva": "Lord Shiva, a calm ascetic god with EXACTLY TWO ARMS, pale ash-blue skin smeared with sacred ash, matted locks piled high with a crescent moon, a vertical third eye, a cobra around his neck, rudraksha beads, tiger-skin around the waist.",
 "yoganidra": "Yoga Nidra, the goddess of cosmic sleep, with exactly two arms: skin and flowing veil the deep night-blue of a starry sky with tiny glittering stars, dreamy half-closed eyes, a thin silver crescent crown, a soft silver glow.",
 "vaikhanasa": "King Vaikhanasa, a young devout king with exactly two arms, warm brown skin, a thin moustache, a modest gold crown, saffron silk with a gold border, a tulsi bead necklace, a worried tender face.",
 "andal": "Andal, a young Tamil girl saint of about fifteen with EXACTLY TWO ARMS, warm brown skin, hair tied in a large side knot (kondai) with jasmine, white and red namam on the forehead, a green silk pavadai with gold border, simple gold earrings, NO crown.",
}
SLEEP = "Lord Vishnu is LYING DOWN ASLEEP, stretched out on his side on the coils of the great many-hooded serpent Adisesha, his EYES FIRMLY CLOSED, head resting on one arm, completely still; he is NOT sitting up, NOT standing, NOT awake."
NOPEOPLE = "No people, no human, god or demon figures anywhere in the picture."
ONE = lambda n: f"Exactly one {n} in the picture, no duplicate of him."

# id: (scene, chars to show via reference, chars described in words only, extra lines)
R = {
 "B1-06": ("Close view of an open golden temple doorway glowing in darkness, an empty stone threshold, mysterious.", [], [], [NOPEOPLE]),
 "B1-10": ("In a dark cave, the sleeping Lord Vishnu lies stretched out on the stone floor; a radiant eight-armed goddess bursts out of golden light rising from his body.", ["ekadasi"], ["vishnu"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")]),
 "B1-13": ("Ancient palm-leaf manuscripts unrolled on a temple floor beside one small brass lamp, their bundles tied with thread.", [], [], [NOPEOPLE, "No letters or writing on the leaves, only faint lines."]),
 "B1-15": ("Lord Vishnu asleep on the serpent Adisesha in the dark cosmic ocean, the whole universe dim and waiting around him.", ["vishnu"], [], [SLEEP]),
 "B2-01": ("Eleven small brass oil lamps in a single row on a temple step at night, the eleventh lamp glowing brightest.", [], [], [NOPEOPLE, "Exactly eleven lamps."]),
 "B2-04": ("A Tamil family keeping the Ekadasi fast at night in a village house: a mother in a saree, a father in a white veshti, and two children, sitting awake singing devotional songs before one oil lamp and an empty plate.", [], [], ["Each woman wears a saree and has a woman's face; each man wears a veshti and has a man's face."]),
 "B2-06": ("An old Tamil GRANDMOTHER (an elderly woman with grey hair in a bun, wearing a white cotton saree, a woman's face) telling a story in a lamp-lit village courtyard, children gathered around listening wide-eyed.", [], [], ["The storyteller is a woman, not a man."]),
 "B2-07": ("Out of a swirling cosmic darkness Papa Purusha, the embodiment of sin, takes form: a huge hunched smoky black figure with glowing ember eyes.", ["papa"], [], ["Same face and bald head as his reference."]),
 "B2-11": ("The southern side of Yama's realm: a deep red glow, smoke and fire, and a crowd of grey suffering souls (men and women) reaching upward in torment.", [], [], ["No king, no crowned figure, no lamp."]),
 "B2-18": ("Papa Purusha alone and frightened, running towards a distant glowing indigo-blue figure of Lord Vishnu on a golden throne.", ["papa"], [], ["The only other figure is the four-armed indigo-blue Lord Vishnu, far away and small."]),
 "B2-18b": ("Closer: Papa Purusha alone and frightened, mid-run, looking back over his shoulder, his work undone.", ["papa"], [], ["Papa Purusha is the only figure."]),
 "B2-21": ("Papa Purusha, now tiny like a small dark wisp of smoke, slipping down into a heap of white cooked rice on a green banana leaf.", [], ["papa"], ["Papa Purusha is tiny, only a hand's height. No other figures."]),
 "B2-24": ("A tender image: Ekadasi Devi as a protective mother, her golden light falling over devotees of every age who kneel around her feet.", ["ekadasi"], [], ["She holds her eight weapons; she does not hug anyone."]),
 "B2-24b": ("Closer: Ekadasi Devi looking down with a mother's tender smile, golden light falling on the bowed heads of devotees at her feet.", ["ekadasi"], [], ["She holds her eight weapons; she does not hug anyone."]),
 "B3-06": ("The asura city of Chandravati on a dark plain seen from afar: black fortress walls, crimson banners, fires burning on its towers under a stormy sky.", [], [], [NOPEOPLE]),
 "B3-07": ("Mura leading a huge army of horned, dark-skinned asura demons charging up through the clouds towards the golden gates of heaven, war banners flying.", [], ["mura"], ["Every soldier has a head, horns and no crown."]),
 "B3-10": ("Mura placing ONE gold crown on the head of a hollow-eyed new Indra seated on heaven's golden throne, smirking.", [], ["mura"], ["Exactly one crown in the picture, the one in Mura's hands; Mura himself is bald.", "Mura holds no sword."]),
 "B3-12": ("Mura with both arms raised high, a newly made sun blazing between his two hands and a pale new moon rising beside it, the sky turning a strange colour.", [], ["mura"], ["Mura has exactly two arms and holds no sword."]),
 "B3-13": ("The sun hanging in the sky with an enormous dark shadow-hand closing around it, the whole world below lit only through its fingers.", [], [], [NOPEOPLE]),
 "B3-14": ("Heaven's sacred gardens and halls deserted: empty golden pavilions, dry lotus ponds, dead leaves blowing.", [], [], [NOPEOPLE]),
 "B3-18": ("The devas arriving at the shore of the milk ocean, where Lord Vishnu lies asleep on the coiled serpent Adisesha over the water, far from them.", [], ["vishnu"], [SLEEP]),
 "B3-19": ("Close view of Lord Vishnu lying asleep on the coils of Adisesha floating on the water, his peaceful face with eyes closed, the serpent's hoods arched over his head.", ["vishnu"], [], [SLEEP]),
 "B3-20": ("Indra kneeling at the water's edge, palms joined above his head, crying out, the other devas behind him bowed low, his white elephant Airavata behind him.", ["indra"], [], ["Airavata has exactly one trunk and four tusks."]),
 "B3-25": ("Lord Vishnu seated on the back of the giant eagle Garuda flying through the sky, the relieved devas following behind towards a dark city on the horizon.", ["vishnu"], [], ["Vishnu holds the discus, the conch, the mace and a lotus: one in each of his four hands, nothing else."]),
 "B3-26": ("Mura standing alone outside the dark city walls, roaring at the sky, the devas scattering in fear.", [], ["mura"], ["Mura holds one sword."]),
 "B3-28": ("Close view of Lord Vishnu's face, eyes red with anger, drawing a great bow with an arrow.", ["vishnu"], [], ["His front two hands draw the bow; his back two hands hold the discus and the conch. Exactly four hands."]),
 "B3-29": ("A rain of shining arrows falling on an army of horned, dark-skinned asura demons cowering under raised shields.", [], [], ["The soldiers are demons with horns and fangs, not humans, no crowns."]),
 "B3-30": ("The Sudarshana discus flying in a blazing arc across the battlefield, cutting down rows of horned asuras; Lord Vishnu far behind, his hand empty where it was thrown.", [], ["vishnu"], ["Exactly one discus in the picture."]),
 "B4-02": ("Mura and Lord Vishnu locked in bare-handed wrestling, gripping each other's shoulders, no weapons at all.", [], ["mura", "vishnu"], ["Mura's two hands grip Vishnu's shoulders; Vishnu's front two hands grip Mura's arms, his back two hands are raised empty. No sword, no mace, no discus.", "Every hand belongs clearly to one arm."]),
 "B4-03": ("The two still wrestling bare-handed, locked together, as the sky above them cycles from day to night, seasons passing over the battlefield.", [], ["mura", "vishnu"], ["No weapons at all."]),
 "B4-05": ("Low view of Mura's feet dug deep into the cracked earth, his legs straining, not giving a single step.", [], ["mura"], ["Mura is bare-handed, no sword."]),
 "B4-07": ("An ancient palm-leaf manuscript lit by one brass lamp, a single line on the leaf glowing gold.", [], [], [NOPEOPLE, "No letters or readable writing, only a glowing line."]),
 "B4-08": ("Lord Vishnu fallen to one knee on the battlefield, head bowed, his discus lowered in one hand, defeated.", ["vishnu"], [], ["Exactly one discus, held in his upper right hand."]),
 "B4-12": ("A great dark cave mouth in a snowy cliff, carved stone lions on either side of the entrance, darkness inside.", [], [], [NOPEOPLE]),
 "B4-13": ("A single finger tracing a line on an old palm-leaf manuscript by lamplight, close-up of one hand only.", [], [], ["Only one hand in the picture, no faces, no other people. No readable letters."]),
 "B4-14": ("A cross-section view of an immensely long cave tunnel stretching deep into a mountain, one small doorway of light at its front.", [], [], [NOPEOPLE]),
 "B4-17": ("The world without a protector: a dim false sun over empty heavens, a few devas asleep on cold rocks.", [], [], ["Every sleeping figure has two arms; no loose hands."]),
 "B4-18": ("Mura kneeling on the battlefield studying a trail of footprints leading north.", [], ["mura"], []),
 "B4-19": ("Mura striding through a snowstorm over the mountains, one sword strapped on his back, both hands empty.", [], ["mura"], ["Exactly one sword."]),
 "B4-22": ("From Mura's view down the tunnel: Lord Vishnu lying asleep at the far end of the cave in a pool of soft light.", [], ["vishnu"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")]),
 "B5-01": ("Deep in the black cave, a golden light swelling out of the body of Lord Vishnu who lies asleep on the floor, Mura's raised sword frozen in the foreground.", [], ["vishnu"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")]),
 "B5-02": ("A radiant eight-armed goddess stepping out of golden light beside Lord Vishnu, who lies asleep on the cave floor.", ["ekadasi"], ["vishnu"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")]),
 "B5-05": ("Ekadasi Devi standing protectively between Lord Vishnu, who lies asleep on the cave floor behind her, and Mura, who raises his sword.", ["ekadasi"], ["vishnu", "mura"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor"), "The sleeping figure IS Lord Vishnu (indigo-blue, four arms). No other figures."]),
 "B5-06": ("Mura stunned, eyes wide, glancing back over his shoulder at the cave's single doorway behind him.", [], ["mura"], []),
 "B5-07": ("Mura laughing arrogantly, his sword pointing at the eight-armed goddess Ekadasi Devi who stands calm before him.", ["ekadasi"], ["mura"], ["The goddess is Ekadasi Devi with eight arms and her weapons, not a plain woman."]),
 "B5-10": ("Mura staggering backwards, sweating, holding ONE chipped sword, his feet slipping on the cave floor.", [], ["mura"], ["Exactly one sword."]),
 "B5-14": ("Grey ash falling like rain through a dark empty cave in shafts of golden light.", [], [], [NOPEOPLE]),
 "B5-20": ("Ekadasi Devi bowing her head humbly as she answers, her front two hands joined at her chest.", ["ekadasi"], [], ["Her front two hands are joined; her other six hands hold sword, bow, arrow, trident, discus and conch. Eight hands in total, no more."]),
 "B5-22": ("Ekadasi Devi with a wise smile, one front hand raising three fingers.", ["ekadasi"], [], ["One front hand shows three fingers; her other seven hands hold sword, bow, arrow, trident, discus, conch and lotus. Eight hands in total."]),
 "B5-24": ("A vision of heaven's treasures floating in golden clouds: a jewelled throne, a pot of nectar, celestial palaces.", [], [], [NOPEOPLE]),
 "B5-25": ("Ekadasi Devi speaking her wish, one hand extended over a vision of holy rivers with tiny pilgrims bathing below.", ["ekadasi"], [], ["Every arm in the picture belongs to Ekadasi; no arms from the edges of the frame."]),
 "B5-28": ("Lord Vishnu placing his lower right hand on Ekadasi Devi's head in blessing, light passing from him into her.", ["vishnu", "ekadasi"], [], ["Vishnu: lower right hand on her head, upper right hand the discus, upper left hand the conch, lower left hand the mace. Exactly four hands."]),
 "B5-30b": ("Closer: two small clay lamps side by side on a temple step under the night sky with ONE crescent moon.", [], [], [NOPEOPLE, "Exactly one moon and exactly two lamps."]),
 "B5-31": ("The Srirangam temple at dawn on Vaikunta Ekadasi, crowds of Tamil devotees in festival dress, the great gopuram glowing.", [], [], ["Women wear sarees and have women's faces; men wear veshtis and shawls and have men's faces."]),
 "B5-32": ("Inside the cave again: Lord Vishnu lying asleep on the cave floor, the goddess's golden light rising from within him.", [], ["vishnu"], [SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")]),
 "B5-33": ("Lord Vishnu asleep on the serpent Adisesha, a protective golden glow spreading over the whole sleeping world around him.", ["vishnu"], [], [SLEEP]),
 "B6-01": ("An old illustrated palm-leaf manuscript of the Bhagavatam open on a low wooden stand, one brass lamp beside it.", [], [], [NOPEOPLE, "Palm leaves, not a paper book; no readable letters."]),
 "B6-04": ("King Ambarisha alone, humbly sweeping the stone floor of a Vishnu temple with a broom.", ["ambarisha"], [], [ONE("King Ambarisha")]),
 "B6-06": ("The Sudarshana discus glowing quietly on a pedestal in an empty palace shrine.", [], [], [NOPEOPLE]),
 "B6-07": ("King Ambarisha and his QUEEN (a woman in a red silk saree with a woman's face, jasmine in her hair) keeping a fast through the night before one lamp, thin and serene, the moon overhead.", ["ambarisha"], [], [ONE("King Ambarisha"), "The second figure is a woman."]),
 "B6-08": ("King Ambarisha at dawn pouring milk from a pot held in his two hands over a small Vishnu idol, a river behind.", ["ambarisha"], [], [ONE("King Ambarisha"), "He is the only person."]),
 "B6-10": ("King Ambarisha alone, about to sit down before a banana leaf meal.", ["ambarisha"], [], [ONE("King Ambarisha"), "He is the only person."]),
 "B6-12": ("King Ambarisha bending forward and touching the feet of the standing sage Durvasa in welcome.", ["ambarisha", "durvasa"], [], ["Ambarisha's two hands touch Durvasa's feet; Durvasa's right hand holds his staff, his left hand his water pot. No lamp near the hands."]),
 "B6-14": ("A water clock in a brass bowl slowly sinking, the shadow on a palace sundial moving, time running out.", [], [], [NOPEOPLE]),
 "B6-14b": ("Closer: the water clock bowl sinking in water, a sundial shadow beside it.", [], [], [NOPEOPLE]),
 "B6-15": ("King Ambarisha alone, torn between two choices, seated before his untouched meal, deep in thought.", ["ambarisha"], [], [ONE("King Ambarisha")]),
 "B6-16": ("King Ambarisha consulting a group of old bearded priests in a palace hall.", ["ambarisha"], [], [ONE("King Ambarisha"), "The priests have no crowns."]),
 "B6-17": ("Close view of King Ambarisha lifting a small cup of water to his lips with his right hand.", ["ambarisha"], [], ["Right hand holds the cup; left hand rests on his knee. Exactly two hands."]),
 "B6-20": ("Durvasa trembling with rage, tearing a lock of matted hair from his head with his right hand.", ["durvasa"], [], ["Right hand pulls his hair; left hand holds his staff. Exactly two hands, no water pot."]),
 "B6-21": ("A terrifying fiery FEMALE demon, a woman made of fire with long flaming hair and a woman's face, bursting out of a flung lock of hair, sword in hand, the ground cracking.", [], [], ["She is a woman. No other people."]),
 "B6-22": ("King Ambarisha standing perfectly still, palms joined, as a fiery female demon (a woman made of fire) rushes at him.", ["ambarisha"], [], ["The demon is a woman."]),
 "B6-27": ("Durvasa kneeling before Lord Shiva seated on snowy Kailasa, Shiva gently refusing, his right hand pointing elsewhere.", ["durvasa", "shiva"], [], ["Shiva: right hand points, left hand holds his trident. Exactly two hands."]),
 "B6-29": ("Lord Vishnu speaking gently with his lower right hand on his heart, his face full of love.", ["vishnu"], [], ["Lower right hand on his heart, upper right hand the discus, upper left hand the conch, lower left hand the mace. Exactly four hands."]),
 "B6-29b": ("Closer, three-quarter view: Lord Vishnu's face full of love, his lower right hand on his heart.", ["vishnu"], [], ["Exactly four hands: heart, discus, conch, mace."]),
 "B6-30": ("Lord Vishnu pointing with his lower right hand back towards the earth and a tiny distant palace.", ["vishnu"], [], ["Lower right hand points, upper right hand the discus, upper left hand the conch, lower left hand the mace. Exactly four hands."]),
 "B6-31": ("Durvasa kneeling and clutching King Ambarisha's feet with both hands, his staff lying on the floor; the king shocked and humble.", ["durvasa", "ambarisha"], [], ["The staff lies flat on the ground, no one holds it."]),
 "B6-38": ("King Vaikhanasa pouring water from a pot held in both hands as an offering; above him flowers rain from the sky and his father's glowing soul (a whole man, head and body) rises in light.", ["vaikhanasa"], [], ["The father has a full head and body."]),
 "B6-40": ("The great golden Vaikuntha doorway glowing alone in darkness, waiting, an empty threshold.", [], [], [NOPEOPLE]),
 "B7-01": ("An empty dark void before creation: no sun, no moon, no land, only faint swirling mist and fading stars.", [], [], [NOPEOPLE, "No buildings, no temple."]),
 "B7-02": ("A boundless primordial ocean under a black sky, waves stretching to every horizon.", [], [], [NOPEOPLE, "No buildings, no lamps."]),
 "B7-03": ("Lord Vishnu asleep on the many-hooded serpent Adisesha floating on the endless dark ocean.", ["vishnu"], [], [SLEEP]),
 "B7-04": ("Lord Vishnu lying asleep on Adisesha on the dark ocean; a long lotus stalk rises from his navel and on the open lotus high above sits the four-faced Lord Brahma.", ["brahma"], ["vishnu"], [SLEEP]),
 "B7-05": ("An illuminated old palm-leaf manuscript page with a goddess painted in its border, lit by a lamp.", [], [], ["Only the small painted goddess in the border, two arms, no other figures. No readable letters."]),
 "B7-06": ("Madhu and Kaitabha, two huge asuras, rising out of the dark ocean beside the sleeping Lord Vishnu, born full-grown and roaring.", [], ["madhu", "kaitabha", "vishnu"], [SLEEP]),
 "B7-08": ("Brahma trembling on his lotus high above, looking down at Lord Vishnu lying asleep on Adisesha on the ocean far below.", ["brahma"], ["vishnu"], [SLEEP]),
 "B7-09": ("Lord Vishnu lying asleep on Adisesha; the dreamlike goddess of sleep, Yoga Nidra, made of starry darkness, rests over his closed eyes.", ["yoganidra"], ["vishnu"], [SLEEP]),
 "B7-10": ("Brahma on the lotus with his front two hands joined, singing a hymn upwards, glowing light rising from him.", ["brahma"], [], ["Front two hands joined, back two hands hold a palm-leaf manuscript and a rosary. Exactly four hands. No letters."]),
 "B7-13": ("Lord Vishnu awake, rising up from the serpent on the ocean to face Madhu and Kaitabha who charge at him across the waves, their eyes red with rage.", [], ["vishnu", "madhu", "kaitabha"], ["Dynamic diagonal composition, seen from the side; not a front-facing lineup."]),
 "B7-14": ("Lord Vishnu wrestling the two giant asuras bare-handed on the churning ocean, waves exploding around them.", [], ["vishnu", "madhu", "kaitabha"], ["No weapons at all; bodies locked in grappling, seen from the side. Every hand belongs clearly to one arm."]),
 "B7-15": ("Madhu and Kaitabha laughing proudly with arms crossed over their chests, their weapons lying on the ground at their feet.", [], ["madhu", "kaitabha"], ["They hold nothing; the club and trident lie on the ground."]),
 "B7-15b": ("Closer: Madhu and Kaitabha grinning with arms crossed, weapons on the ground.", [], ["madhu", "kaitabha"], ["They hold nothing."]),
 "B7-17": ("The two asuras looking around in alarm at the endless ocean, whispering to each other with a cunning plan.", [], ["madhu", "kaitabha"], []),
 "B7-18": ("Madhu and Kaitabha grinning slyly, gesturing at the water everywhere.", [], ["madhu", "kaitabha"], []),
 "B7-19": ("Lord Vishnu grown vast as a mountain, his thighs spread like dry land over the ocean, the two small asuras laid upon his lap, his discus raised.", [], ["vishnu", "madhu", "kaitabha"], ["Vishnu is enormous; the asuras are tiny on his lap."]),
 "B7-21b": ("Closer: the same old priest (white beard, white veshti and white upper cloth) telling the story to listening devotees, lamp-lit temple at night.", [], [], ["The priest wears white only."]),
 "B7-22b": ("Closer: the two dying asuras Madhu (black) and Kaitabha (red) lying side by side on Lord Vishnu's lap, faces peaceful, looking up at him.", [], ["vishnu", "madhu", "kaitabha"], ["Both asuras have their own full head and body, clearly separate."]),
 "B7-23": ("The two asuras raising joined palms weakly in a last prayer, weapons fallen on the ground.", [], ["madhu", "kaitabha"], ["Both hands of each asura are joined; they hold nothing."]),
 "B7-24": ("Seen from behind: Madhu and Kaitabha walking through a great open golden doorway into light, Lord Vishnu beside the door holding it open.", [], ["vishnu", "madhu", "kaitabha"], []),
 "B8-03": ("Srirangam island seen from high above between two rivers at dawn, the temple glowing like heaven on earth.", [], [], [NOPEOPLE]),
 "B8-09": ("Montage, two halves: left, Ekadasi Devi rising out of golden light from Lord Vishnu asleep in a cave; right, Yoga Nidra rising from Lord Vishnu asleep on the ocean.", ["ekadasi", "yoganidra"], ["vishnu"], ["The sleeping figure in both halves is Lord Vishnu: indigo-blue, four arms, gold crown."]),
 "B8-11": ("King Ambarisha lifting the kneeling sage Durvasa up by his shoulders, forgiving him; Durvasa's staff lies on the floor.", ["ambarisha", "durvasa"], [], ["The staff lies flat on the ground; no one holds it."]),
 "B8-12": ("A father's glowing soul (a whole man) rising out of fire into golden light above, as his son King Vaikhanasa prays below with joined palms, standing outside the fire.", ["vaikhanasa"], [], []),
 "B8-13": ("Seen from behind: Madhu and Kaitabha walking through a golden doorway into Vaikuntha's light.", [], ["madhu", "kaitabha"], []),
 "B8-14": ("A dissolve between the single dark doorway of a cave and the glowing Paramapada doorway of a temple, the same shape.", [], [], [NOPEOPLE]),
 "B8-15": ("The golden Paramapada doorway wide open, light pouring out onto an empty threshold.", [], [], [NOPEOPLE]),
 "B8-17": ("Seen from behind: Andal in a temple garden at dawn raising a flower garland with both hands to place it on her own head, a Tulsi plant beside her.", ["andal"], [], ["Both her hands hold the garland; no parrot. Exactly two hands."]),
}

FOCUS = re.compile(r" The characters are the clear focus:.*?sharp silhouettes against the background\.", re.S)


def build(base, sid):
    scene, refd, words, extra = R[sid]
    p = base["prompt"]
    st = p.find("No writing of any kind.")
    tail = p[st:].replace("Warm oil-lamp light.", "Warm golden light.")
    chars = refd + words
    if not chars:
        tail = FOCUS.sub("", tail).replace(", so the figures pop", "")
        head = f"The image is a wide cinematic 3:2 frame showing exactly this: {scene} "
        return {**base, "refs": [], "prompt": re.sub(r"\s+", " ", head + " ".join(extra) + " " + tail), "dropped": []}
    head = (f"The image is a wide cinematic 3:2 frame showing this exact moment of the story, which decides the pose, action, "
            f"expression, camera angle and setting: {scene} " + " ".join(extra) + " ")
    body = ""
    if refd:
        head += ("The character reference pictures fix ONLY each character's identity (face, skin colour, hair and headwear, costume); "
                 "do NOT copy their sheet pose, their hand positions or the plain background. ")
        for i, c in enumerate(refd, 1):
            body += f"The {c} shown in <Picture {i}> is <Subject {i}>, fully preserved in identity: {IDENT[c]} "
    for c in words:
        body += IDENT[c] + " "
    return {**base, "refs": [f"char-{c}.jpg" for c in refd], "prompt": re.sub(r"\s+", " ", head + body + tail), "dropped": words}


if __name__ == "__main__":
    out = sys.argv[1]
    ns = json.load(open("config/h3/vaikunta_h3_image_shots_nostyle.json", encoding="utf8"))
    r1 = {s["id"]: s for s in json.load(open("config/h3/vaikunta_h3_image_shots_retry1.json", encoding="utf8"))["shots"]}
    by = {s["id"]: r1.get(s["id"], s) for s in ns["shots"]}
    ns["shots"] = [build(by[i], i) for i in R]
    ns["note"] = "rubric redo v1 (12-16): 106 stills that failed vaikunta_still_review_rubric_v1; see tsl/h3/redo_rubric.py"
    json.dump(ns, open(out, "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(len(ns["shots"]), "shots ->", out)
