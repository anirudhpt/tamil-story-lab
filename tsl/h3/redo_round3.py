#!/usr/bin/env python3
"""Round 3: the 28 stills that still failed the rubric after redo2 (12-17).

  python tsl/h3/redo_round3.py OUT.json

Patterns and fixes (see /mnt/project-files/step5_vaikunta/vaikunta_redo2_review.md):
  * second Vishnu next to the sleeping one -> Vishnu by reference once + "only ONE Lord Vishnu", other figures named by colour
  * Ekadasi > 8 arms when gesturing -> no gestures; every hand holds one of her 8 weapons
  * crowns on bald characters -> words only + explicit no-crown line
  * painted letters -> blank leaves, no manuscripts
  * extra arms in action -> side view, back arms hidden
"""
import json, sys
sys.path.insert(0, __file__.rsplit("/", 1)[0])
from redo_rubric import R, build, SLEEP, NOPEOPLE

FLOOR = SLEEP.replace("on the coils of the great many-hooded serpent Adisesha", "on the cave floor")
ONEV = "There is ONLY ONE Lord Vishnu in the whole picture, the sleeping one; no second blue figure, no standing Vishnu."
EK8 = "Ekadasi has EXACTLY EIGHT ARMS and every one of her eight hands holds one weapon: sword, bow, arrow, trident, discus, conch, lotus, shield. No empty hands, no joined palms, no gesture."
NOCROWN = "{} is completely bald with NO crown, NO helmet, NO band, NO jewel on the head."

R3 = {
 "B1-10": ("In a dark cave, Lord Vishnu lies asleep on the stone floor; above his body a golden light rises and in it appears a radiant golden-skinned goddess in a crimson saree with eight arms.", ["vishnu"], [], [FLOOR, ONEV, "The goddess has golden skin, not blue.", EK8]),
 "B2-07": ("Out of swirling cosmic darkness, Papa Purusha, the embodiment of sin, takes form: a huge hunched smoky black figure with glowing ember eyes, alone in the void.", [], ["papa"], ["Papa Purusha is the ONLY figure. No gods, no temples, no other people.", NOCROWN.format("Papa Purusha")]),
 "B2-18b": ("Closer: Papa Purusha alone and frightened, mid-run, looking back over his shoulder.", [], ["papa"], ["Papa Purusha is the only figure.", NOCROWN.format("Papa Purusha")]),
 "B2-21": ("Close-up on a green banana leaf with a heap of white cooked rice; a tiny wisp of dark smoke shaped like a little hunched man slips down into the rice.", [], [], [NOPEOPLE.replace("No people", "No full-size people"), "The smoke figure is tiny, smaller than a finger."]),
 "B3-28": ("Side profile close-up of Lord Vishnu drawing a great bow with an arrow, his eyes red with anger.", ["vishnu"], [], ["Strict side profile; only his front two arms are visible, drawing the bow. No other arms, no discus, no conch."]),
 "B4-05": ("Low close-up of only the legs and feet of a black-skinned demon dug deep into cracked earth, straining.", [], [], ["Only two black legs and feet in the picture, nothing above the knees. No other people."]),
 "B4-07": ("A single blank dry palm leaf lying beside one brass lamp, a streak of golden light glowing across the leaf.", [], [], [NOPEOPLE, "The leaf is completely blank: no letters, no marks, no lines of writing."]),
 "B4-08": ("Lord Vishnu fallen to one knee on the battlefield, head bowed, defeated, his discus resting on the ground beside him.", ["vishnu"], [], ["Exactly one discus in the picture, on the ground. Exactly four arms."]),
 "B4-13": ("Extreme close-up of one fingertip touching a blank dry palm leaf in lamplight.", [], [], ["Only one hand, no faces. The leaf is completely blank: no letters, no marks."]),
 "B4-22": ("Looking down a long dark cave tunnel: at the far end, small in the frame, Lord Vishnu lies asleep in a pool of soft light.", ["vishnu"], [], [FLOOR, "Lord Vishnu is the ONLY figure in the picture; nothing in the foreground."]),
 "B5-01": ("Deep in the black cave Lord Vishnu lies asleep on the floor and golden light swells out of his body; in the foreground the black-skinned horned demon Mura raises a sword.", ["vishnu"], ["mura"], [FLOOR, ONEV, "The attacker is Mura: charcoal-black skin, ram horns, tusks, not blue.", NOCROWN.format("Mura")]),
 "B5-02": ("A radiant golden-skinned eight-armed goddess stepping out of golden light beside Lord Vishnu, who lies asleep on the cave floor.", ["vishnu"], [], [FLOOR, ONEV, "The goddess has golden skin and a crimson saree.", EK8]),
 "B5-05": ("In the cave, the golden-skinned eight-armed goddess Ekadasi stands with her back to Lord Vishnu, who lies asleep on the floor behind her, and faces the black horned demon Mura who raises his sword.", ["vishnu"], ["mura"], [FLOOR, ONEV, "Three figures only: the sleeping Vishnu, the golden goddess, the black demon.", "The goddess has golden skin, eight arms each holding a weapon, a crimson saree.", NOCROWN.format("Mura")]),
 "B5-06": ("Mura stunned, eyes wide, glancing back over his shoulder at the cave's single doorway behind him.", [], ["mura"], [NOCROWN.format("Mura")]),
 "B5-14": ("Grey ash falling like rain through a dark empty cave in shafts of golden light, an empty stone floor.", [], [], [NOPEOPLE, "Nothing lying on the floor except ash."]),
 "B5-20": ("Ekadasi Devi bowing her head humbly, eyes lowered, answering softly.", ["ekadasi"], [], [EK8]),
 "B5-22": ("Close-up of Ekadasi Devi's face and shoulders with a wise, knowing smile.", ["ekadasi"], [], ["Head and shoulders only; her hands are out of frame."]),
 "B5-25": ("Ekadasi Devi standing on a cliff, looking down with compassion at holy rivers far below where tiny pilgrims bathe.", ["ekadasi"], [], [EK8]),
 "B5-32": ("Inside the cave: Lord Vishnu alone, lying asleep on the cave floor, a golden light rising from within his body.", ["vishnu"], [], [FLOOR, "Lord Vishnu is the only figure; no other face or body."]),
 "B6-20": ("The sage Durvasa trembling with rage, tearing a lock of matted hair from his topknot with his right hand, his left hand on his staff.", [], ["durvasa"], [NOCROWN.replace("completely bald with ", "").format("Durvasa") + " Only his grey matted topknot.", "Exactly two hands."]),
 "B7-01": ("Pure darkness before creation: an empty black void with faint swirling mist and a few fading stars.", [], [], [NOPEOPLE, "No buildings, no temple, no moon, no sun, no land."]),
 "B7-10": ("Lord Brahma on a pink lotus singing a hymn upward, his front two hands joined, golden light rising from him.", ["brahma"], [], ["Front two hands joined; back two hands hold a rosary and a lotus flower. Exactly four arms. No books, no leaves, no letters."]),
 "B7-13": ("Side view: Lord Vishnu rising up from the serpent on the dark ocean to face Madhu and Kaitabha, who charge at him across the waves.", ["vishnu"], ["madhu", "kaitabha"], ["Vishnu seen in side profile; only two of his arms are visible, his fists raised. Exactly three figures.", "Neither demon wears a crown."]),
 "B7-14": ("Wide side view: Lord Vishnu grappling the two giant asuras on the churning ocean, waves exploding.", ["vishnu"], ["madhu", "kaitabha"], ["Vishnu's front two hands grip the demons' shoulders; his back two arms are raised empty. Every hand clearly belongs to one arm. No weapons."]),
 "B7-18": ("Madhu and Kaitabha grinning slyly, gesturing at the water everywhere.", [], ["madhu", "kaitabha"], [NOCROWN.format("Kaitabha"), NOCROWN.format("Madhu")]),
 "B7-19": ("Lord Vishnu grown vast as a mountain, seated, his thighs spread like land over the ocean, two tiny asuras lying on his lap, the discus raised in his upper right hand.", ["vishnu"], ["madhu", "kaitabha"], ["Exactly four arms: discus, conch, and two hands resting on his knees. The asuras are tiny."]),
 "B8-09": ("Montage in two halves: left, the golden eight-armed goddess Ekadasi rising out of golden light from Lord Vishnu asleep in a cave; right, the night-blue goddess Yoga Nidra rising from Lord Vishnu asleep on the ocean.", ["ekadasi", "yoganidra"], ["vishnu"], [EK8, "Yoga Nidra has exactly two arms."]),
 "B8-12": ("An old father's glowing soul (grey beard, white cloth) rising out of a fire pit into golden light; his son King Vaikhanasa kneels in prayer on the ground beside the fire, outside it.", ["vaikhanasa"], [], ["The son is NOT in the fire. The father looks older than the son."]),
}

if __name__ == "__main__":
    R.update(R3)
    ns = json.load(open("config/h3/vaikunta_h3_image_shots_redo2.json", encoding="utf8"))
    by = {s["id"]: s for s in ns["shots"]}
    ns["shots"] = [build(by[i], i) for i in R3]
    ns["note"] = "rubric redo round 3 (12-17): 28 stills that still failed after redo2; tsl/h3/redo_round3.py"
    json.dump(ns, open(sys.argv[1], "w", encoding="utf8"), ensure_ascii=False, indent=1)
    print(len(ns["shots"]))
