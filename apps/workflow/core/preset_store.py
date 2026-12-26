# -*- coding: utf-8 -*-
"""工作流预设与六维创意素材库持久化仓库（服装/背景/妆容/表情/动作/相机，本地 JSON 存储）。"""

from __future__ import annotations

import copy
import datetime
import json
import threading
import uuid
from pathlib import Path

from .gemini_cli import DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE, DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE

DEFAULT_OUTFIT_PRESETS = [
    {
        "id": "outfit_1",
        "tag": "女团首选",
        "name": "奶白一字肩针织 + 低腰牛仔短裙 + 银腰链",
        "prompt": (
            "Change her outfit completely to a sweet-chic K-pop dance look: a fitted cream-white "
            "off-shoulder ribbed knit crop top with delicate tie detail, paired with a low-rise "
            "light-wash frayed denim mini skirt, a fine layered silver waist chain around her slim "
            "waist, and a thin silver pendant necklace."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_2",
        "tag": "Y2K辣妹",
        "name": "白灰撞色插肩 Baby Tee + 炭灰百褶超短裙",
        "prompt": (
            "Change her outfit completely to a Y2K streetwear dance look: a fitted cropped "
            "white-and-charcoal raglan baby tee with contrast trim exposing her toned midriff, "
            "paired with a low-rise dark charcoal pleated micro mini skirt, a sleek silver-buckle "
            "waist belt with thin chain accent, and a minimal silver necklace."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_3",
        "tag": "轻运动稳",
        "name": "酒红半拉链露腰上衣 + 炭灰运动热裤",
        "prompt": (
            "Change her outfit completely to a sleek sporty dance outfit: a fitted cropped deep "
            "burgundy half-zip mock-neck athletic top with white contrast piping, paired with "
            "low-rise fitted dark charcoal sporty micro shorts with white side trim and a delicate "
            "silver waist chain."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_4",
        "tag": "学院甜酷",
        "name": "浅灰短款针织开衫 + 深藏青低腰百褶短裙",
        "prompt": (
            "Change her outfit completely to a clean sweet-cool dance look: a fitted cropped "
            "light-grey knit cardigan top (fastened at chest, showing slim waist) paired with a "
            "low-rise dark navy pleated mini skirt and a delicate silver chain belt."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_5",
        "tag": "圣诞甜妹",
        "name": "樱桃红丝绒娃娃领连衣短裙 + 白色毛绒袖口",
        "prompt": (
            "Change her outfit completely to a sweet modest winter-princess Christmas dress: a tailored "
            "long-sleeve cherry-red velvet A-line mini skater dress with a white lace-trimmed Peter Pan "
            "collar, white satin bow tie at the neckline, plush white faux-fur cuffs and hem trim, and "
            "a cute miniature red-velvet Santa bow hairclip."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_6",
        "tag": "纯欲奶萌",
        "name": "淡粉挂脖蕾丝针织 + 浅蓝微喇牛仔裤",
        "prompt": (
            "Change her outfit completely to a soft pure-desire Korean look: a fitted pastel baby-pink "
            "ribbed knit cardigan layered over a delicate white lace-trim camisole top, paired with "
            "high-waisted light-blue slim-fit flare jeans and a dainty pearl-and-silver necklace."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_7",
        "tag": "新中式",
        "name": "月白盘扣改良短旗袍上衣 + 墨黑高腰A字短裙",
        "prompt": (
            "Change her outfit completely to a modern Neo-Chinese dance look: a fitted cropped "
            "moonlight-white jacquard mandarin-collar top with delicate traditional frog buttons and "
            "soft cap sleeves, paired with a tailored ink-black high-waisted A-line mini skirt and a "
            "delicate jade-accent silver pendant."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_8",
        "tag": "暗黑甜酷",
        "name": "黑色修身短袖露腰T + 多层银腰链黑色热裤",
        "prompt": (
            "Change her outfit completely to a sleek dark sweet-cool idol look: a fitted cropped "
            "jet-black short-sleeve cotton tee hugging her waist, paired with tailored black denim "
            "mini shorts accented with a layered fine silver waist chain and minimal silver choker."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_9",
        "tag": "法式温柔",
        "name": "奶油鹅黄方领泡泡袖短上衣 + 米白百褶短裙",
        "prompt": (
            "Change her outfit completely to a romantic French chic dance look: a fitted butter-yellow "
            "square-neck short puff-sleeve blouse with subtle ruching at the waist, paired with a "
            "creamy-white flared pleated mini skirt and a delicate gold chain necklace."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_10",
        "tag": "清冷御姐",
        "name": "修身白衬衫短款 + 黑色细领带 + 深灰百褶裙",
        "prompt": (
            "Change her outfit completely to a sharp cool-chic idol look: a tailored crisp white "
            "cropped button-up shirt with a slim black satin tie loosely knotted at the collar, paired "
            "with a dark charcoal pleated mini skirt and subtle silver belt hardware."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_11",
        "tag": "多巴胺",
        "name": "薄荷绿条纹短款针织 + 白色牛仔A字短裙",
        "prompt": (
            "Change her outfit completely to a vibrant fresh dopamine look: a fitted cropped "
            "mint-green and white horizontal-striped soft knit short-sleeve top, paired with a crisp "
            "white denim A-line mini skirt and playful colorful beaded bracelet."
        ),
        "builtin": True,
    },
    {
        "id": "outfit_12",
        "tag": "海盐日系",
        "name": "雾霾蓝海军风短款水手上衣 + 奶白百褶裙",
        "prompt": (
            "Change her outfit completely to a fresh Japanese sea-salt sailor dance outfit: a fitted "
            "cropped dusty-blue sailor-collar short-sleeve top with crisp white double-stripe trim "
            "and a neat navy ribbon bow, paired with a clean cream-white pleated mini skirt."
        ),
        "builtin": True,
    },
]

DEFAULT_BACKGROUND_PRESETS = [
    {
        "id": "bg_korean_bedroom",
        "tag": "韩系卧室",
        "name": "韩系午后阳光卧室（奶油墙 + 白纱帘柔和逆光）",
        "prompt": (
            "Replace the original background completely with a bright minimalist Korean bedroom "
            "featuring warm cream walls, sheer white curtains filtering soft afternoon sunlight, "
            "and a subtle tidy bed edge softly out of focus in the rear."
        ),
        "builtin": True,
    },
    {
        "id": "bg_dance_studio",
        "tag": "舞蹈室",
        "name": "现代木地板舞蹈练习室（暖木地板 + 柔和顶光）",
        "prompt": (
            "Replace the original background completely with a clean modern dance practice room "
            "with light warm oak flooring, soft overhead diffused studio lights, and a clean "
            "light-grey studio wall behind her (no distracting clutter or mirror clones)."
        ),
        "builtin": True,
    },
    {
        "id": "bg_french_living",
        "tag": "法式客厅",
        "name": "简约法式奶油客厅（石膏线条墙 + 虚化绿植）",
        "prompt": (
            "Replace the original background completely with an aesthetic French minimalist living "
            "room corner with subtle warm beige wall molding, a soft green indoor plant slightly "
            "out of focus, and natural window daylight."
        ),
        "builtin": True,
    },
    {
        "id": "bg_urban_dusk",
        "tag": "暮色街拍",
        "name": "城市暮色轻街拍（暖色街灯散景 + 前置柔光）",
        "prompt": (
            "Replace the original background completely with a softly blurred urban evening street "
            "sidewalk with warm distant bokeh shop lights and flattering front phone-fill lighting "
            "on the dancer."
        ),
        "builtin": True,
    },
    {
        "id": "bg_christmas_room",
        "tag": "节日氛围",
        "name": "暖灯圣诞树居家角落（柔和串灯散景 + 奶油墙）",
        "prompt": (
            "Replace the original background completely with a cozy cream-walled apartment corner "
            "featuring a softly glowing decorated Christmas tree with warm golden fairy lights "
            "gently out of focus behind her and flattering warm indoor front lighting."
        ),
        "builtin": True,
    },
    {
        "id": "bg_sunlit_balcony",
        "tag": "阳光窗边",
        "name": "极简落地窗阳光阳台（通透自然日照 + 柔和帘影）",
        "prompt": (
            "Replace the original background completely with a bright minimalist indoor balcony "
            "beside floor-to-ceiling sheer white curtains, soft natural daylight streaming across "
            "light wood floors, and clean bright neutral walls."
        ),
        "builtin": True,
    },
    {
        "id": "bg_vintage_cafe",
        "tag": "复古咖啡馆",
        "name": "木质复古咖啡馆窗边（暖调氛围灯 + 浅景深虚化）",
        "prompt": (
            "Replace the original background completely with a quiet aesthetic wooden cafe interior "
            "near a sunny window, warm amber pendant lights and tidy wooden shelves softly blurred "
            "in the background."
        ),
        "builtin": True,
    },
    {
        "id": "bg_night_bedroom",
        "tag": "晚间氛围",
        "name": "居家暖黄落地灯卧室（氛围夜灯 + 柔和前置补光）",
        "prompt": (
            "Replace the original background completely with a cozy evening bedroom illuminated by "
            "a warm floor lamp in the rear corner casting gentle golden shadows on a clean warm-beige "
            "wall, paired with soft natural front smartphone fill light on her face."
        ),
        "builtin": True,
    },
    {
        "id": "bg_sunset_rooftop",
        "tag": "晚霞天台",
        "name": "城市黄昏微风天台（粉橘晚霞天空 + 柔光逆光发丝）",
        "prompt": (
            "Replace the original background completely with an open urban rooftop terrace at golden "
            "hour with a soft pastel pink-orange sunset sky, distant blurred city skyline, and warm "
            "rim light catching her dark brown hair."
        ),
        "builtin": True,
    },
    {
        "id": "bg_clean_pastel",
        "tag": "极简纯墙",
        "name": "极简暖米白纯色室内墙面（零杂物高焦点突出人物）",
        "prompt": (
            "Replace the original background completely with a clean minimalist warm off-white plaster "
            "indoor wall with subtle natural daylight gradient and soft floor-level shadow, keeping "
            "100% visual focus on the dancer with zero background clutter."
        ),
        "builtin": True,
    },
]

DEFAULT_MAKEUP_PRESETS = [
    {
        "id": "makeup_peach",
        "tag": "蜜桃水光",
        "name": "清透水光蜜桃粉（原生甜感，不改五官骨相）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while applying a fresh sheer "
            "peach-pink blush, natural wispy lashes, and hydrated glossy rose-pink lips."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_apricot",
        "tag": "杏仁奶茶",
        "name": "纯欲杏仁奶茶（低饱和暖调质感，不改五官骨相）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while styling her makeup in a soft "
            "warm apricot-milk-tea tone with diffused matte-satin blush and warm glossy "
            "nude-coral lips."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_strawberry",
        "tag": "元气草莓",
        "name": "元气草莓嫩妆（微醺腮红 + 果汁水光唇）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while enhancing her cheeks with a "
            "subtle youthful strawberry-pink flush, subtle lower-lash highlight, and juicy tinted "
            "pink lip gloss."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_cool_petal",
        "tag": "清冷花瓣",
        "name": "低饱和清冷微粉（透亮冷调底妆 + 淡花瓣唇）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while using a clean low-saturation "
            "cool-toned porcelain base, minimal muted rose blush, and sheer petal-pink satin lips."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_idol_glitter",
        "tag": "女团碎钻",
        "name": "女团碎钻卧蚕妆（细闪卧蚕 + 清晰睫毛 + 镜面粉唇）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while applying subtle K-pop idol "
            "under-eye fine shimmer on her natural aegyo-sal, wispy separated lashes, soft rosy "
            "cheeks, and mirror-gloss berry-pink lips."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_winter_apple",
        "tag": "冬日微醺",
        "name": "冬日微醺红苹果妆（鼻尖耳廓淡红 + 柔雾红茶唇）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while adding a delicate winter-blush "
            "apple-red flush across her cheeks and nose tip, soft natural brows, and glossy "
            "warm rose-tea lips."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_clean_bare",
        "tag": "白开水妆",
        "name": "清透白开水伪素颜（极淡自然润唇 + 细腻原生肤感）",
        "prompt": (
            "Keep her exact facial bone structure unchanged with ultra-natural Douyin clean-girl "
            "no-makeup makeup: translucent dewy skin, barely-there soft pink tint on cheeks, and "
            "hydrated sheer natural pink lip balm."
        ),
        "builtin": True,
    },
    {
        "id": "makeup_sweet_cool",
        "tag": "甜酷橘棕",
        "name": "轻甜酷微烟熏橘棕（自然拉长眼尾 + 低饱和裸棕唇）",
        "prompt": (
            "Keep her exact facial bone structure unchanged while adding a delicate soft-brown "
            "winged eyeliner tail, muted peach-tan contour blush, and glossy caramel-rose lips."
        ),
        "builtin": True,
    },
]

DEFAULT_EXPRESSION_PRESETS = [
    {
        "id": "expr_sweet_smile",
        "tag": "甜美直视",
        "name": "甜美直视镜头微笑（自然亮眼 + 温柔弯唇）",
        "prompt": (
            "Maintain warm, bright direct eye contact with the camera and a relaxed genuine sweet "
            "smile strictly following @Image1's own natural teeth alignment and gentle smile curve."
        ),
        "builtin": True,
    },
    {
        "id": "expr_playful_wink",
        "tag": "俏皮Wink",
        "name": "卡点俏皮眨眼 Wink + 灵动挑眉甜笑",
        "prompt": (
            "Deliver a playful beat-synced single-eye wink into the camera with a light cheeky "
            "head tilt and sweet smile strictly faithful to @Image1's facial anatomy and expressions."
        ),
        "builtin": True,
    },
    {
        "id": "expr_headtilt_gaze",
        "tag": "纯欲歪头",
        "name": "微歪头纯欲凝视（眼神温柔清澈 + 嘴角轻扬）",
        "prompt": (
            "Hold an endearing slightly tilted-head gaze straight into the lens with bright clear "
            "eyes, soft relaxed lips gently curving upward, strictly matching @Image1's expressions."
        ),
        "builtin": True,
    },
    {
        "id": "expr_shy_giggle",
        "tag": "害羞甜笑",
        "name": "害羞轻笑 + 眼神灵动闪躲再回看镜头",
        "prompt": (
            "Show a cute shy giggle with natural eye crinkles, briefly glancing playfully aside "
            "before locking sparkling eyes back onto the camera, keeping @Image1's exact smile and teeth."
        ),
        "builtin": True,
    },
    {
        "id": "expr_cool_smirk",
        "tag": "甜酷卡点",
        "name": "女团甜酷表情管理（卡点冷酷凝视切甜美扬嘴角）",
        "prompt": (
            "Switch smoothly on the beat between poised cool-chic idol eye contact and a confident "
            "sweet corner-of-mouth smile, strictly preserving @Image1's exact facial features."
        ),
        "builtin": True,
    },
    {
        "id": "expr_lip_bite",
        "tag": "轻咬下唇",
        "name": "俏皮轻抿/轻咬下唇 + 娇俏眼神互动",
        "prompt": (
            "Include a brief natural playful light lower-lip bite with sparkling eye contact into "
            "the lens, transitioning smoothly into a sweet relaxed smile true to @Image1's features."
        ),
        "builtin": True,
    },
    {
        "id": "expr_pout_cute",
        "tag": "元气嘟嘴",
        "name": "元气轻嘟嘴卖萌 + 弯眼笑切换",
        "prompt": (
            "Mix a brief adorable subtle pout on the beat hit with an immediate bright crescent-eye "
            "sweet smile, strictly locking lips, teeth, and facial proportions to @Image1."
        ),
        "builtin": True,
    },
    {
        "id": "expr_lipsync_groove",
        "tag": "自然跟唱",
        "name": "松弛对口型跟唱 + 随节拍自然轻笑",
        "prompt": (
            "Perform relaxed natural subtle lip-syncing and micro-smiles synced to the upbeat lyrics "
            "and rhythm, keeping every lip shape and tooth detail strictly faithful to @Image1."
        ),
        "builtin": True,
    },
    {
        "id": "expr_over_shoulder",
        "tag": "回眸浅笑",
        "name": "侧身回眸浅笑杀（眼神钩人 + 柔和甜感）",
        "prompt": (
            "Glance gracefully back over her shoulder toward the camera with a luminous sweet smile "
            "and bright expressive eyes, preserving @Image1's exact profile and jawline."
        ),
        "builtin": True,
    },
    {
        "id": "expr_aloof_queen",
        "tag": "清冷轻御",
        "name": "清冷轻御姐淡定注视（松弛微抬下巴 + 淡然笑意）",
        "prompt": (
            "Keep an effortless poised cool-elegant gaze with a subtly lifted chin and calm gentle "
            "hint of a smile, strictly locking all micro-expressions to @Image1."
        ),
        "builtin": True,
    },
]

DEFAULT_ACTION_PRESETS = [
    {
        "id": "act_eye_peace_cheek",
        "tag": "经典手势舞",
        "name": "眼角比耶 + 食指轻点脸颊 + 俏皮勾手",
        "prompt": (
            "Perform crisp cute Douyin hand-gesture dance moves: a playful peace sign near the corner "
            "of her eye, index finger lightly tapping her cheek and chin on the beat, and fluid wrist flicks."
        ),
        "builtin": True,
    },
    {
        "id": "act_hip_sway_waist",
        "tag": "扭胯律动",
        "name": "流畅左右扭胯 + 单手轻扶腰线随拍律动",
        "prompt": (
            "Hit smooth rhythmic left-right hip isolations and waist sways synchronized to the bass "
            "beats with one hand resting lightly near her slim waist and natural flowing hair motion."
        ),
        "builtin": True,
    },
    {
        "id": "act_side_shoulder_pop",
        "tag": "侧身抖肩",
        "name": "侧身三四分站姿 + 连续节拍抖肩回眸",
        "prompt": (
            "Pivot cleanly into a three-quarter side profile facing slightly sideways, hitting crisp "
            "beat-synced shoulder and hip pulses while looking brightly back toward the lens."
        ),
        "builtin": True,
    },
    {
        "id": "act_lens_cover_hook",
        "tag": "捂镜头转场",
        "name": "前倾贴近镜头 + 张开手掌轻捂镜头卡点转场",
        "prompt": (
            "Lean playfully forward toward the smartphone camera and sweep an open hand cleanly across "
            "the lens on a punchy beat hit as a snappy cover-lens transition hook."
        ),
        "builtin": True,
    },
    {
        "id": "act_heart_kiss",
        "tag": "比心飞吻",
        "name": "胸前双手比心 + 俏皮单手飞吻定格",
        "prompt": (
            "Bring both hands together at chest height to form a clean cute finger/hand heart on the "
            "chorus beat, followed by a light playful blown-kiss gesture toward the camera."
        ),
        "builtin": True,
    },
    {
        "id": "act_hair_flip_sway",
        "tag": "撩发甜酷",
        "name": "轻撩耳侧长发 + 随节拍自然微甩头",
        "prompt": (
            "Gracefully brush her long straight dark brown hair softly behind one ear with a light "
            "rhythmic hair toss and subtle upper-body groove synced to the music."
        ),
        "builtin": True,
    },
    {
        "id": "act_arm_wave_snap",
        "tag": "手臂Wave",
        "name": "灵动双臂波浪 Wave + 精准卡点定格",
        "prompt": (
            "Execute sleek rhythmic arm waves and crisp hand-frame poses around her face and shoulders, "
            "hitting sharp micro-pauses cleanly on the snare and bass drops."
        ),
        "builtin": True,
    },
    {
        "id": "act_step_in_hook",
        "tag": "开场入镜钩子",
        "name": "开场侧步滑入画面 + 退步切换中景全身律动",
        "prompt": (
            "Open with an engaging 0-2s hook sliding smoothly from the side into close-up chest framing, "
            "then step cleanly backward into a centered mid-thigh dance frame on the beat drop."
        ),
        "builtin": True,
    },
    {
        "id": "act_cat_paw_bounce",
        "tag": "元气猫爪",
        "name": "俏皮双拳猫爪律动 + 轻快小碎步摇摆",
        "prompt": (
            "Perform bouncy cute cat-paw hand gestures at chest level paired with light rhythmic "
            "shoulder bounces and cheerful side-to-side steps."
        ),
        "builtin": True,
    },
    {
        "id": "act_spin_pose_outro",
        "tag": "转身定格收尾",
        "name": "轻盈小半圈转身 + 封面眼神定格收尾",
        "prompt": (
            "Finish with a graceful half-turn sway that flares her skirt naturally, landing in a "
            "centered cover-worthy eye-contact pause with a relaxed genuine smile and slight head tilt (no waving goodbye)."
        ),
        "builtin": True,
    },
]

DEFAULT_CAMERA_PRESETS = [
    {
        "id": "cam_iphone18pro_indoor",
        "name": "iPhone 18 Pro · 室内自然光主摄",
        "ios_version": "iOS 20.2",
        "aperture": "f/1.78",
        "shutter": "1/60 s",
        "iso": 125,
        "focal_length": "6.765 mm",
        "focal_35mm": "24 mm",
        "exposure_bias": "0.0 EV",
        "white_balance": "Auto",
        "builtin": True,
    },
    {
        "id": "cam_iphone18pro_night",
        "name": "iPhone 18 Pro · 夜景柔光高感",
        "ios_version": "iOS 20.2",
        "aperture": "f/1.78",
        "shutter": "1/30 s",
        "iso": 400,
        "focal_length": "6.765 mm",
        "focal_35mm": "24 mm",
        "exposure_bias": "+0.3 EV",
        "white_balance": "Auto",
        "builtin": True,
    },
    {
        "id": "cam_iphone18pro_daylight",
        "name": "iPhone 18 Pro · 阳光窗边高快门",
        "ios_version": "iOS 20.2",
        "aperture": "f/1.78",
        "shutter": "1/120 s",
        "iso": 64,
        "focal_length": "6.765 mm",
        "focal_35mm": "24 mm",
        "exposure_bias": "0.0 EV",
        "white_balance": "Auto",
        "builtin": True,
    },
]

VALID_STYLE_KINDS = ("outfits", "backgrounds", "makeups", "expressions", "actions", "cameras")


def _now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def build_builtin_workflows() -> list[dict]:
    """构建 3 套开箱即用的可视化节点流预设模板。"""
    now = _now_iso()
    exact_nodes = [
        {
            "id": "n_viral",
            "type": "viral_source",
            "position": {"x": 60, "y": 70},
            "data": {
                "label": "爆款视频源",
                "candidate_id": "",
                "douyin_url": "",
                "fps": 2.0,
            },
        },
        {
            "id": "n_face",
            "type": "character_model",
            "position": {"x": 60, "y": 310},
            "data": {
                "label": "基础人模锁定",
                "character_id": "default_base_face",
                "layout_type": "four_panel",
                "identity_desc_override": "",
            },
        },
        {
            "id": "n_style",
            "type": "style_transform",
            "position": {"x": 60, "y": 540},
            "data": {
                "label": "六维造型与表演配置",
                "generation_mode": "exact_replica",
                "outfit_preset_id": "outfit_1",
                "outfit": DEFAULT_OUTFIT_PRESETS[0]["prompt"],
                "outfit_label": DEFAULT_OUTFIT_PRESETS[0]["name"],
                "background_preset_id": "bg_korean_bedroom",
                "background": DEFAULT_BACKGROUND_PRESETS[0]["prompt"],
                "makeup_preset_id": "makeup_peach",
                "makeup": DEFAULT_MAKEUP_PRESETS[0]["prompt"],
                "expression_preset_ids": ["expr_sweet_smile"],
                "expression": DEFAULT_EXPRESSION_PRESETS[0]["prompt"],
                "expression_label": DEFAULT_EXPRESSION_PRESETS[0]["tag"],
                "action_preset_ids": [],
                "action": "",
                "action_label": "",
                "choreography_note": "",
                "duration": 10,
                "aspect_ratio": "9:16",
            },
        },
        {
            "id": "n_prompt",
            "type": "cli_prompt",
            "position": {"x": 410, "y": 240},
            "data": {
                "label": "本地 CLI 写词与预检（动作复刻）",
                "generation_mode": "exact_replica",
                "engine": "cli",
                "cli_provider": "agy",
                "cli_bin": "",
                "model": "",
                "custom_args_template": "",
                "system_prompt_template": DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE,
                "manual_prompt": "",
                "enforce_preflight": True,
            },
        },
        {
            "id": "n_muse",
            "type": "muse_generate",
            "position": {"x": 760, "y": 180},
            "data": {
                "label": "Muse Video 2.0 生成",
                "generation_mode": "exact_replica",
                "duration": 10,
                "aspect_ratio": "9:16",
                "poll_interval": 8,
                "max_wait": 700,
                "auto_cloud_recover": True,
                "dry_run": False,
                "reuse_existing_job_id": "",
            },
        },
        {
            "id": "n_qa",
            "type": "local_model_qa",
            "position": {"x": 1110, "y": 220},
            "data": {
                "label": "本地模型强制验收 QA",
                "cli_provider": "agy",
                "cli_bin": "",
                "model": "",
                "custom_args_template": "",
                "fps": 2.0,
                "auto_retry_on_fail": 1,
                "record_pitfall_on_fail": True,
                "strict_all_6_gates": True,
            },
        },
        {
            "id": "n_pkg",
            "type": "metadata_package",
            "position": {"x": 1460, "y": 220},
            "data": {
                "label": "iPhone 18 Pro 封装入库",
                "camera_preset_id": "cam_iphone18pro_indoor",
                "ios_version": "iOS 20.2",
                "aperture": "f/1.78",
                "shutter": "1/60 s",
                "iso": 125,
                "focal_length": "6.765 mm",
                "focal_35mm": "24 mm",
                "exposure_bias": "0.0 EV",
                "white_balance": "Auto",
                "strip_c2pa": True,
                "output_prefix": "replica",
            },
        },
    ]

    exact_edges = [
        {"id": "e_v_p", "source": "n_viral", "sourceHandle": "video", "target": "n_prompt", "targetHandle": "video"},
        {"id": "e_f_p", "source": "n_face", "sourceHandle": "face", "target": "n_prompt", "targetHandle": "face"},
        {"id": "e_s_p", "source": "n_style", "sourceHandle": "style", "target": "n_prompt", "targetHandle": "style"},
        {"id": "e_v_m", "source": "n_viral", "sourceHandle": "video", "target": "n_muse", "targetHandle": "video"},
        {"id": "e_f_m", "source": "n_face", "sourceHandle": "face", "target": "n_muse", "targetHandle": "face"},
        {"id": "e_p_m", "source": "n_prompt", "sourceHandle": "prompt", "target": "n_muse", "targetHandle": "prompt"},
        {"id": "e_m_q", "source": "n_muse", "sourceHandle": "raw_video", "target": "n_qa", "targetHandle": "raw_video"},
        {"id": "e_f_q", "source": "n_face", "sourceHandle": "face", "target": "n_qa", "targetHandle": "face"},
        {"id": "e_v_q", "source": "n_viral", "sourceHandle": "video", "target": "n_qa", "targetHandle": "video"},
        {"id": "e_p_q", "source": "n_prompt", "sourceHandle": "prompt", "target": "n_qa", "targetHandle": "prompt"},
        {"id": "e_q_k", "source": "n_qa", "sourceHandle": "qa_report", "target": "n_pkg", "targetHandle": "qa_report"},
    ]

    similar_nodes = copy.deepcopy(exact_nodes)
    similar_nodes[2]["data"]["generation_mode"] = "similar_type"
    similar_nodes[2]["data"]["label"] = "同类二创造型配置（防相似原创）"
    similar_nodes[2]["data"]["expression_preset_ids"] = ["expr_sweet_smile", "expr_playful_wink"]
    similar_nodes[2]["data"]["expression"] = (
        DEFAULT_EXPRESSION_PRESETS[0]["prompt"] + " " + DEFAULT_EXPRESSION_PRESETS[1]["prompt"]
    )
    similar_nodes[2]["data"]["expression_label"] = "甜美直视 + 俏皮Wink"
    similar_nodes[2]["data"]["action_preset_ids"] = ["act_eye_peace_cheek", "act_hip_sway_waist"]
    similar_nodes[2]["data"]["action"] = (
        DEFAULT_ACTION_PRESETS[0]["prompt"] + " " + DEFAULT_ACTION_PRESETS[1]["prompt"]
    )
    similar_nodes[2]["data"]["action_label"] = "经典手势舞 + 扭胯律动"
    similar_nodes[2]["data"]["choreography_note"] = "仅吸收原片爆款钩子与节奏感，所有动作姿态、机位构图与手势全部做全新原创改编，彻底拉开相似度"
    similar_nodes[3]["data"]["label"] = "本地 CLI 拆解类型与原创脚本"
    similar_nodes[3]["data"]["generation_mode"] = "similar_type"
    similar_nodes[3]["data"]["system_prompt_template"] = DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE
    similar_nodes[4]["data"]["generation_mode"] = "similar_type"
    similar_nodes[4]["data"]["label"] = "Muse 图生视频原创直出"
    similar_nodes[6]["data"]["output_prefix"] = "similar"
    similar_edges = [e for e in copy.deepcopy(exact_edges) if e["id"] != "e_v_m"]

    cloud_nodes = [
        {
            "id": "n_cloud",
            "type": "muse_cloud_source",
            "position": {"x": 100, "y": 140},
            "data": {
                "label": "Muse 云端/历史成品源",
                "cloud_name": "",
                "folder": "workspace/imagine_media",
                "local_name": "",
                "existing_job_id": "",
            },
        },
        {
            "id": "n_face",
            "type": "character_model",
            "position": {"x": 100, "y": 400},
            "data": {
                "label": "基础人模基准",
                "character_id": "default_base_face",
                "layout_type": "four_panel",
                "identity_desc_override": "",
            },
        },
        {
            "id": "n_qa",
            "type": "local_model_qa",
            "position": {"x": 490, "y": 230},
            "data": {
                "label": "本地模型强制验收 QA",
                "cli_provider": "agy",
                "cli_bin": "",
                "model": "",
                "custom_args_template": "",
                "fps": 2.0,
                "auto_retry_on_fail": 0,
                "record_pitfall_on_fail": True,
                "strict_all_6_gates": True,
            },
        },
        {
            "id": "n_pkg",
            "type": "metadata_package",
            "position": {"x": 880, "y": 230},
            "data": {
                "label": "iPhone 18 Pro 封装入库",
                "camera_preset_id": "cam_iphone18pro_indoor",
                "ios_version": "iOS 20.2",
                "aperture": "f/1.78",
                "shutter": "1/60 s",
                "iso": 125,
                "focal_length": "6.765 mm",
                "focal_35mm": "24 mm",
                "exposure_bias": "0.0 EV",
                "white_balance": "Auto",
                "output_prefix": "cloud_verified",
            },
        },
    ]
    cloud_edges = [
        {"id": "ec_c_q", "source": "n_cloud", "sourceHandle": "raw_video", "target": "n_qa", "targetHandle": "raw_video"},
        {"id": "ec_f_q", "source": "n_face", "sourceHandle": "face", "target": "n_qa", "targetHandle": "face"},
        {"id": "ec_q_k", "source": "n_qa", "sourceHandle": "qa_report", "target": "n_pkg", "targetHandle": "qa_report"},
    ]

    return [
        {
            "id": "preset_exact_replica",
            "name": "完整动作复刻全自动流水线",
            "description": "爆款参考视频 + 基础人模 + 六维造型/表情选库 → 本地 agy CLI 写词与避坑预检 → Muse Video 2.0 复刻 → 本地模型强制 6 关验收 → iPhone 18 Pro 元数据封装入库",
            "tags": ["完整动作复刻", "全自动", "强制模型QA"],
            "builtin": True,
            "nodes": exact_nodes,
            "edges": exact_edges,
            "viewport": {"x": 40, "y": 40, "zoom": 0.78},
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "preset_similar_type",
            "name": "同类爆款二创原创流水线",
            "description": "拆解参考爆款类型与留人钩子，自由点选服装/背景/妆容/表情/动作库，仅上传基础人模 @Image1 由 Muse 原创直出同类型新视频并经本地模型强制验收",
            "tags": ["同类二创", "原创脚本", "去重高"],
            "builtin": True,
            "nodes": similar_nodes,
            "edges": similar_edges,
            "viewport": {"x": 40, "y": 40, "zoom": 0.78},
            "created_at": now,
            "updated_at": now,
        },
        {
            "id": "preset_cloud_qa",
            "name": "云端/历史成片强制模型验收流水线",
            "description": "从 Muse 云端成品库或本机历史未验收成片拉取视频 → 抽 2fps 拼图 → 本地模型严格 QA-1..QA-6 验收 → 通过即无损封装 iPhone 18 Pro 元数据",
            "tags": ["云端成片", "强制模型QA", "零额度测试"],
            "builtin": True,
            "nodes": cloud_nodes,
            "edges": cloud_edges,
            "viewport": {"x": 60, "y": 60, "zoom": 0.9},
            "created_at": now,
            "updated_at": now,
        },
    ]


class PresetStore:
    """线程安全地管理工作流预设（workflows.json）与六维创意素材库（style_presets.json）。"""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.workflows_file = data_dir / "workflows.json"
        self.styles_file = data_dir / "style_presets.json"
        self._lock = threading.RLock()
        self._ensure_initialized()

    def _default_styles_payload(self) -> dict:
        return {
            "schema_version": 2,
            "updated_at": _now_iso(),
            "outfits": copy.deepcopy(DEFAULT_OUTFIT_PRESETS),
            "backgrounds": copy.deepcopy(DEFAULT_BACKGROUND_PRESETS),
            "makeups": copy.deepcopy(DEFAULT_MAKEUP_PRESETS),
            "expressions": copy.deepcopy(DEFAULT_EXPRESSION_PRESETS),
            "actions": copy.deepcopy(DEFAULT_ACTION_PRESETS),
            "cameras": copy.deepcopy(DEFAULT_CAMERA_PRESETS),
        }

    def _ensure_initialized(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with self._lock:
            if not self.workflows_file.exists():
                payload = {"schema_version": 1, "updated_at": _now_iso(), "workflows": build_builtin_workflows()}
                self.workflows_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            if not self.styles_file.exists():
                self.styles_file.write_text(
                    json.dumps(self._default_styles_payload(), ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )

    # ---------- Workflows ----------

    def list_workflows(self) -> list[dict]:
        self._ensure_initialized()
        with self._lock:
            data = json.loads(self.workflows_file.read_text(encoding="utf-8"))
            wfs = data.get("workflows") or []
            existing_ids = {w.get("id") for w in wfs}
            changed = False
            builtins = build_builtin_workflows()
            builtin_map = {bw["id"]: bw for bw in builtins}
            for bw in builtins:
                if bw["id"] not in existing_ids:
                    wfs.append(bw)
                    changed = True
            for w in wfs:
                is_sim_wf = w.get("id") == "preset_similar_type"
                for n in w.get("nodes") or []:
                    if n.get("type") == "cli_prompt":
                        nd = n.setdefault("data", {})
                        if not str(nd.get("system_prompt_template") or "").strip():
                            mode = nd.get("generation_mode") or ("similar_type" if is_sim_wf else "exact_replica")
                            nd["generation_mode"] = mode
                            nd["system_prompt_template"] = (
                                DEFAULT_SIMILAR_TYPE_SYSTEM_TEMPLATE
                                if mode == "similar_type"
                                else DEFAULT_EXACT_REPLICA_SYSTEM_TEMPLATE
                            )
                            changed = True
                if w.get("id") in builtin_map and w.get("builtin"):
                    for n in w.get("nodes") or []:
                        if n.get("type") == "style_transform" and is_sim_wf:
                            nd = n.setdefault("data", {})
                            if not str(nd.get("choreography_note") or "").strip():
                                nd["choreography_note"] = "仅吸收原片爆款钩子与节奏感，所有动作姿态、机位构图与手势全部做全新原创改编，彻底拉开相似度"
                                changed = True
                            if not nd.get("action_preset_ids"):
                                nd["action_preset_ids"] = ["act_eye_peace_cheek", "act_hip_sway_waist"]
                                nd["action"] = DEFAULT_ACTION_PRESETS[0]["prompt"] + " " + DEFAULT_ACTION_PRESETS[1]["prompt"]
                                nd["action_label"] = "经典手势舞 + 扭胯律动"
                                changed = True
            if changed:
                data["workflows"] = wfs
                data["updated_at"] = _now_iso()
                self.workflows_file.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            return wfs

    def get_workflow(self, wf_id: str) -> dict | None:
        return next((w for w in self.list_workflows() if w.get("id") == wf_id), None)

    def create_workflow(self, body: dict) -> dict:
        with self._lock:
            wfs = self.list_workflows()
            now = _now_iso()
            wf = {
                "id": f"wf_{uuid.uuid4().hex[:10]}",
                "name": str(body.get("name") or "未命名工作流预设").strip(),
                "description": str(body.get("description") or "").strip(),
                "tags": [str(t).strip() for t in (body.get("tags") or []) if str(t).strip()][:8],
                "builtin": False,
                "nodes": body.get("nodes") if isinstance(body.get("nodes"), list) else [],
                "edges": body.get("edges") if isinstance(body.get("edges"), list) else [],
                "viewport": body.get("viewport") if isinstance(body.get("viewport"), dict) else {"x": 0, "y": 0, "zoom": 0.85},
                "created_at": now,
                "updated_at": now,
            }
            wfs.insert(0, wf)
            self._save_workflows(wfs)
            return wf

    def update_workflow(self, wf_id: str, body: dict) -> dict | None:
        with self._lock:
            wfs = self.list_workflows()
            target = next((w for w in wfs if w.get("id") == wf_id), None)
            if not target:
                return None
            if "name" in body and str(body["name"]).strip():
                target["name"] = str(body["name"]).strip()
            if "description" in body:
                target["description"] = str(body["description"] or "").strip()
            if "tags" in body and isinstance(body["tags"], list):
                target["tags"] = [str(t).strip() for t in body["tags"] if str(t).strip()][:8]
            if isinstance(body.get("nodes"), list):
                target["nodes"] = body["nodes"]
            if isinstance(body.get("edges"), list):
                target["edges"] = body["edges"]
            if isinstance(body.get("viewport"), dict):
                target["viewport"] = body["viewport"]
            target["updated_at"] = _now_iso()
            self._save_workflows(wfs)
            return target

    def duplicate_workflow(self, wf_id: str, new_name: str = "") -> dict | None:
        src = self.get_workflow(wf_id)
        if not src:
            return None
        cloned = copy.deepcopy(src)
        cloned["name"] = new_name.strip() or f"{src['name']} (副本)"
        return self.create_workflow(cloned)

    def delete_workflow(self, wf_id: str) -> tuple[bool, str]:
        with self._lock:
            wfs = self.list_workflows()
            target = next((w for w in wfs if w.get("id") == wf_id), None)
            if not target:
                return False, "预设不存在"
            if target.get("builtin"):
                return False, "内置官方模板不可删除，可复制为自定义预设后修改"
            wfs = [w for w in wfs if w.get("id") != wf_id]
            self._save_workflows(wfs)
            return True, ""

    def _save_workflows(self, wfs: list[dict]) -> None:
        payload = {"schema_version": 1, "updated_at": _now_iso(), "workflows": wfs}
        tmp = self.workflows_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.workflows_file)

    # ---------- Six-Axis Creative Library (Outfits / Backgrounds / Makeups / Expressions / Actions / Cameras) ----------

    def get_style_presets(self) -> dict:
        self._ensure_initialized()
        with self._lock:
            data = json.loads(self.styles_file.read_text(encoding="utf-8"))
            defaults = self._default_styles_payload()
            changed = False
            for kind in VALID_STYLE_KINDS:
                cur_list = data.get(kind)
                if not isinstance(cur_list, list):
                    data[kind] = defaults[kind]
                    changed = True
                    continue
                cur_by_id = {x.get("id"): x for x in cur_list if isinstance(x, dict)}
                for item in defaults[kind]:
                    iid = item["id"]
                    if iid not in cur_by_id:
                        cur_list.append(item)
                        changed = True
                    elif item.get("tag") and not cur_by_id[iid].get("tag"):
                        cur_by_id[iid]["tag"] = item["tag"]
                        changed = True
            if changed:
                self._save_styles(data)
            return data

    def add_style_preset(self, kind: str, item: dict, *, dedupe_by_candidate: bool = False) -> dict:
        if kind not in VALID_STYLE_KINDS:
            raise ValueError(f"不支持的素材库分类: {kind}")
        with self._lock:
            data = self.get_style_presets()
            name = str(item.get("name") or "").strip()
            if not name:
                raise ValueError("素材名称不能为空")
            src_cand_id = str(item.get("source_candidate_id") or "").strip()
            existing = None
            if dedupe_by_candidate and src_cand_id:
                existing = next(
                    (
                        x
                        for x in data.get(kind, [])
                        if not x.get("builtin") and str(x.get("source_candidate_id") or "").strip() == src_cand_id
                    ),
                    None,
                )
            rec: dict = (
                dict(existing)
                if existing
                else {
                    "id": f"{kind[:-1]}_{uuid.uuid4().hex[:8]}",
                    "builtin": False,
                    "created_at": _now_iso(),
                }
            )
            rec["tag"] = str(item.get("tag") or rec.get("tag") or "自定义").strip()[:12]
            rec["name"] = name
            rec["updated_at"] = _now_iso()
            for opt_key in ("summary_zh", "source_candidate_id", "source_title", "source_url", "source_type", "ref_image_path", "beat_arc_zh", "motion_clip_id"):
                if opt_key in item and item[opt_key] is not None:
                    val = str(item[opt_key]).strip()
                    if val:
                        rec[opt_key] = val
            if isinstance(item.get("verification"), dict):
                rec["verification"] = copy.deepcopy(item["verification"])
            elif "verification" not in rec and src_cand_id:
                rec["verification"] = {"status": "unverified"}

            if kind == "cameras":
                rec.update(
                    {
                        "ios_version": str(item.get("ios_version") or "iOS 20.2").strip(),
                        "aperture": str(item.get("aperture") or "f/1.78").strip(),
                        "shutter": str(item.get("shutter") or "1/60 s").strip(),
                        "iso": int(item.get("iso") or 125),
                        "focal_length": str(item.get("focal_length") or "6.765 mm").strip(),
                        "focal_35mm": str(item.get("focal_35mm") or "24 mm").strip(),
                        "exposure_bias": str(item.get("exposure_bias") or "0.0 EV").strip(),
                        "white_balance": str(item.get("white_balance") or "Auto").strip(),
                    }
                )
            else:
                prompt = str(item.get("prompt") or "").strip()
                if not prompt:
                    raise ValueError("提示词内容不能为空")
                rec["prompt"] = prompt

            if existing:
                data[kind] = [rec if x.get("id") == existing.get("id") else x for x in data[kind]]
            else:
                data[kind].insert(0, rec)
            self._save_styles(data)
            return rec

    def get_style_preset(self, kind: str, preset_id: str) -> dict | None:
        if kind not in VALID_STYLE_KINDS:
            return None
        data = self.get_style_presets()
        return next((x for x in data.get(kind, []) if x.get("id") == preset_id), None)

    def update_style_preset(self, kind: str, preset_id: str, patch: dict) -> dict | None:
        if kind not in VALID_STYLE_KINDS:
            return None
        with self._lock:
            data = self.get_style_presets()
            target = next((x for x in data.get(kind, []) if x.get("id") == preset_id), None)
            if not target:
                return None
            for k, v in (patch or {}).items():
                if k in ("id", "builtin"):
                    continue
                target[k] = copy.deepcopy(v)
            target["updated_at"] = _now_iso()
            self._save_styles(data)
            return copy.deepcopy(target)

    def delete_style_preset(self, kind: str, preset_id: str) -> tuple[bool, str]:
        if kind not in VALID_STYLE_KINDS:
            return False, "无效的素材库分类"
        with self._lock:
            data = self.get_style_presets()
            target = next((x for x in data.get(kind, []) if x.get("id") == preset_id), None)
            if not target:
                return False, "素材不存在"
            if target.get("builtin"):
                return False, "内置官方素材不可删除"
            data[kind] = [x for x in data[kind] if x.get("id") != preset_id]
            self._save_styles(data)
            return True, ""

    def _save_styles(self, data: dict) -> None:
        data["schema_version"] = 2
        data["updated_at"] = _now_iso()
        tmp = self.styles_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.styles_file)
