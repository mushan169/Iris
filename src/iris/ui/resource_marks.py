"""Iris pictograms for drawing resources, authored on a 48-unit square."""

from colorsys import hsv_to_rgb


def _wheel() -> str:
    arcs = []
    for i in range(72):
        r, g, b = (round(255 * v) for v in hsv_to_rgb(i / 72, 0.76, 1))
        arcs.append(f'<path fill="#{r:02x}{g:02x}{b:02x}" transform="rotate({i * 5} 24 24)" '
                    'd="M23.6 5H26.1L25.1 15H23.6Z"/>')
    return "".join(arcs) + """
        <path d="M13 15L37 19L22 38Z" stroke="white" stroke-width="1.6" fill="none"/>
        <g stroke="white" stroke-width="2">
          <circle cx="13" cy="15" r="3.4" fill="#ff3ee2"/>
          <circle cx="37" cy="19" r="3.4" fill="#baff34"/>
          <circle cx="22" cy="38" r="3.4" fill="#45cfff"/>
        </g>"""


MARKS = {
    "posemy.art": ("#302444", """
        <ellipse cx="23" cy="38" rx="16" ry="3.5" fill="none" stroke="#ab91fb" stroke-width="2"/>
        <circle cx="27" cy="10" r="4.5" fill="#ffb352"/>
        <path d="M8 20L16 14L24 17L32 21L39 14" stroke="#ffb352"
              fill="none" stroke-linejoin="round" stroke-linecap="round" stroke-width="4"/>
        <path d="M20 15L29 17L23 27L17 26Z" fill="#fff4d6"/>
        <path d="M10 35L20 25L29 28L34 37" stroke="#ff9856" stroke-linejoin="round"
              stroke-linecap="round" stroke-width="5" fill="none"/>
        <circle cx="20" cy="25" r="3.5" fill="#fff4d6"/>"""),
    "posemaniacs.com": ("#4c1d2a", """
        <path fill="#ff766b" d="M20 5H28L29 10L39 14L42 22L36 21L31 36L24 43L17 36L12 21L6 22
              L9 14L19 10Z"/>
        <path fill="#df424a" d="M6 22L9 14L15 13L12 21ZM42 22L39 14L33 13L36 21Z
              M15 24L21 27L23 40L17 36ZM33 24L27 27L25 40L31 36Z"/>
        <path fill="none" stroke="#652334" stroke-width="1.8"
              d="M24 15V39M13 14Q24 17 35 14M12 22Q20 26 24 22Q28 26 36 22
                 M19 28H29M20 33H28"/>
        <path fill="#ffb18c" d="M14 14L21 11L24 15L27 11L34 14L24 16Z"/>"""),
    "quickposes.com": ("#ffcd4d", """
        <g fill="none" stroke="#2c2036" stroke-width="4">
          <circle cx="23" cy="27" r="13.5"/>
          <path stroke-linecap="round" d="M19 7H27M23 7V12M35 16L38 13M23 27L30 20"/>
        </g>
        <path fill="#fff3c2" d="M23 17A10 10 0 1 0 33 27H23Z"/>
        <circle cx="23" cy="27" r="3" fill="#2c2036"/>"""),
    "posemaker.org": ("#6b50ce", """
        <path fill="#f5eeff" d="M12 29L6 22Q5 19 8 18Q10 17 17 24V12A2.2 2.2 0 0 1 21.4 12V21H23V7.5
              A2.3 2.3 0 0 1 27.6 7.5V21H29V10A2.3 2.3 0 0 1 33.6 10V23H35V16
              A2.2 2.2 0 0 1 39.4 16V28Q39 36 33 39V42H19V38Z"/>
        <g fill="#a68aff">
          <circle cx="19.3" cy="19" r="1.6"/><circle cx="25.3" cy="15" r="1.7"/>
          <circle cx="31.3" cy="17" r="1.6"/><circle cx="37.2" cy="21" r="1.6"/>
          <path d="M19 27L28 23L35 26L28 26L20 32Z"/>
        </g>"""),
    "bodiesinmotion.photo": ("#152735", """
        <path fill="#ff735a" d="M11 40V32C2 23 5 10 16 8C23 7 28 12 28 19L32 25H28L27 31
              Q27 34 20 33V40Z"/>
        <path fill="#49d9d0" d="M21 40V33C10 22 17 8 26 8Q38 8 38 19L42 25H38L37 31Q37 34 30 33V40Z"/>
        <path fill="#f5efd9" d="M21 40V33Q10 20 21 9Q28 12 28 19L32 25H28L27 31Q27 34 20 33V40Z"/>"""),
    "wapopo.com": ("#134c60", """
        <path fill="none" stroke="#46e4d1" stroke-width="3.7" stroke-linecap="round"
              d="M8 21Q10 37 16 23T22 26Q23 36 31 29M12 39Q24 37 38 39"/>
        <path fill="#ffca58" d="M20 24L34 7Q36 5 38 7L41 10Q42 11 41 13L27 30L18 33Z"/>
        <path fill="#fff5dd" d="M20 24L27 30L18 33ZM31 11L33 9L40 15L38 17Z"/>"""),
    "zhongguose.com": ("#c3372b", """
        <g stroke="#fff1ce" fill="none" stroke-linejoin="round" stroke-linecap="round">
          <rect x="6" y="6" width="36" height="36" rx="6" stroke-width="1.6"/>
          <path stroke-width="3.2" d="M19 11L13 18M17 14H30L25 20M15 20H33V27H15V20V32
               Q15 35 19 35H31Q35 35 35 32M24 21V27"/>
        </g>"""),
    "color.adobe.com": ("#11121a", _wheel()),
    "nipponcolors.com": ("#f5efe3", """
        <circle cx="24" cy="22" r="14" fill="#df4037"/>
        <g stroke="#f5efe3" stroke-width="2" fill="#234d61">
          <path d="M2 41Q14 10 27 41ZM19 41Q33 4 46 41Z"/>
          <path d="M7 41Q14 21 22 41ZM24 41Q33 15 41 41ZM29 41Q33 28 37 41Z"/>
        </g>"""),
    "jonathanpatterson.com": ("#1b2437", """
        <path fill="#939aac" d="M10 22L15 10L25 5L36 10L39 22L35 35L26 42L17 39L14 31Z"/>
        <path fill="#f4e8d2" d="M10 22L15 10L25 5L32 15L23 21L19 21L13 25Z"/>
        <path fill="#cbbfad" d="M13 25L19 21L15 30L22 31L23 21L31 26L26 35L26 42L17 39Z"/>
        <path fill="#525f7b" d="M32 15L36 10L39 22L35 35L26 42L28 31L34 25L30 22Z
              M22 22L32 20L26 25ZM17 34L24 33L26 35Z"/>
        <path fill="#fff5e3" d="M19 21L20 30H15ZM17 36L25 37L23 40L18 39Z"/>"""),
    "film-grab.com": ("#101416", """
        <rect x="5" y="9" width="38" height="30" rx="3" fill="#fbd08c"/>
        <path stroke="#101416" stroke-width="3" stroke-dasharray="4 3" d="M8 13H41M8 35H41"/>
        <rect x="8" y="17" width="32" height="14" fill="#c46743"/>
        <circle cx="30" cy="22" r="4" fill="#fff5c1"/>
        <path d="M8 29L19 20L27 27L33 24L40 28V31H8Z" fill="#23212a"/>"""),
    "shotdeck.com": ("#481832", """
        <rect x="6" y="12" width="29" height="20" rx="3" fill="#fc4364" transform="rotate(-15 20 22)"/>
        <rect x="11" y="16" width="31" height="21" rx="3" fill="#ff9487"/>
        <rect x="14" y="19" width="25" height="15" rx="1" fill="#46172b"/>
        <path fill="none" stroke="#fff6ea" stroke-width="2" d="M17 26V22H22M36 27V31H31"/>"""),
    "pixivision.net": ("#098eea", """
        <path fill="#ffffff" d="M4 24Q24 0 44 24Q24 48 4 24Z"/>
        <circle cx="24" cy="24" r="10" fill="#104fb6"/>
        <circle cx="24" cy="24" r="6" fill="#1ecbfc"/>
        <path fill="#fff" d="M29 10L31 16L37 18L31 20L29 26L27 20L21 18L27 16Z"/>"""),
    "oldbookillustrations.com": ("#704232", """
        <path fill="#d2a375" d="M5 14H43V38Q31 35 24 40Q17 35 5 38Z"/>
        <path fill="#fff1c7" d="M8 10Q15 8 23 13V35Q16 31 8 33ZM40 10Q33 8 25 13V35Q32 31 40 33Z"/>
        <path fill="#c64532" d="M29 11L34 9V24L31.5 21L29 24Z"/>
        <path fill="none" stroke="#b08358" stroke-width="1.6" d="M11 16L20 18M11 21L20 23M11 26L18 27"/>"""),
    "polyhaven.com": ("#203248", """
        <path fill="#79baff" d="M24 5L41 15V33L24 43L7 33V15Z"/>
        <path fill="#9a88fb" d="M7 15L24 24V43L7 33Z"/>
        <path fill="#6170cd" d="M41 15L24 24V43L41 33Z"/>
        <path fill="#c7eaff" d="M24 5L24 24L7 15Z"/>
        <path fill="#ffca60" d="M24 24L41 15L41 33Z"/>
        <path fill="#524697" d="M7 15L24 43L7 33Z"/>"""),
    "ambientcg.com": ("#142d31", """
        <defs><radialGradient id="orb" cx="30%" cy="23%" r="77%">
          <stop offset="0" stop-color="#ffffff"/><stop offset=".54" stop-color="#7cded3"/>
          <stop offset="1" stop-color="#2a777d"/>
        </radialGradient></defs>
        <circle cx="24" cy="24" r="18" fill="url(#orb)"/>
        <g fill="none" stroke="#164952" stroke-width="1.5" stroke-opacity=".7">
          <ellipse cx="24" cy="24" rx="9" ry="18"/>
          <path d="M6 24Q24 15 42 24M9 34Q24 27 39 34M10 13Q24 7 38 13"/>
        </g>"""),
    "textures.com": ("#443033", """
        <path fill="#f38d56" d="M7 11H22V18H7ZM15 20H32V28H15ZM25 30H41V37H25Z"/>
        <path fill="#ffd2a4" d="M25 11H41V18H25ZM7 20H12V28H7ZM7 30H22V37H7Z"/>
        <path fill="#da5d41" d="M35 20H41V28H35Z"/>"""),
    "tips.clip-studio.com": ("#333f50", """
        <path fill="#eef5ff" d="M12 8H33Q40 8 40 15V27Q40 34 33 34H23L13 41V34
              Q6 34 6 27V15Q6 8 12 8Z"/>
        <path fill="#384053" d="M13 29L16 19L26 14L30 19L24 27L15 30L21 24
              A2.4 2.4 0 1 0 19 22Z"/>
        <path fill="#48b59c" d="M26 14L32 9L36 13L30 19Z"/>"""),
    "proko.com": ("#ffb833", """
        <path fill="#2f2121" d="M12 37L20 31L16 27L12 21L13 12Q24 -1 35 12L31 14L34 20L32 21
              L37 27L33 28L31 34L26 35L26 39L16 42Z"/>
        <path fill="#fff2c2" d="M19 16L29 12L31 18L26 20L31 21L34 25L30 26L30 28L26 28L30 30
              L29 32L23 30L18 24Q14 23 16 20L20 22Z"/>"""),
}

# One host, four different searches in the built-in CLIP STUDIO ASSETS catalogue.
ASSETS = {
    "brush": ("#194945", """
        <path fill="#6cead0" d="M16 24L35 7Q43 2 40 11L24 31Z"/>
        <path fill="#f2fffc" d="M16 24L24 31L20 35L13 28Z"/>
        <path fill="#ffb971" d="M6 40Q10 38 10 33Q11 26 17 30Q23 34 17 39Q14 42 6 40Z"/>"""),
    "pose": ("#413478", """
        <circle cx="24" cy="10" r="4.5" fill="#fff5f1"/>
        <path fill="none" stroke="#c5afff" stroke-width="4.5" stroke-linecap="round"
              stroke-linejoin="round" d="M7 13L15 19L24 17L32 19L40 13M24 17V27L14 39M24 27L34 39"/>
        <circle cx="24" cy="27" r="3.8" fill="#fff5f1"/>"""),
    "other_3dmodel,3dhead,3dhand": ("#204476", """
        <path fill="#478fdf" d="M24 7L39 15V32L24 41L9 32V15Z"/>
        <path fill="#8adffa" d="M24 7L39 15L24 24L9 15Z"/>
        <path fill="none" stroke="#e0faff" stroke-linejoin="round" stroke-width="2.5"
              d="M24 7L39 15V32L24 41L9 32V15ZM9 15L24 24L39 15M24 24V41"/>"""),
    "color_set": ("#54233c", """
        <rect x="8" y="8" width="14.5" height="14.5" rx="4" fill="#ff728b"/>
        <rect x="25" y="8" width="14.5" height="14.5" rx="4" fill="#ffd477"/>
        <rect x="8" y="25" width="14.5" height="14.5" rx="4" fill="#b7a1ff"/>
        <rect x="25" y="25" width="14.5" height="14.5" rx="4" fill="#73ead0"/>"""),
}
