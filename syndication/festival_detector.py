"""
Autonomous Indian & Gujarati Festival Detector.
Maintains a rich festival calendar (2026-2027) with special emphasis on
automobile worship days (Vishwakarma Puja, Dussehra/Vahan Puja, Dhanteras),
plus dynamic Gemini AI fallback for detecting any tithi-based or regional celebrations.
"""

import datetime
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

import config
from growth.model_resolver import get_candidate_models

logger = logging.getLogger("festival_detector")
if not logger.handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

HISTORY_FILE = config.OUTPUT_DIR / "festival_history.json"


class FestivalInfo(BaseModel):
    is_festival: bool = True
    festival_name: str
    date_str: str  # YYYY-MM-DD
    significance: str
    motorcycle_theme: str
    greeting_headline: str
    blessing_message_hi: str
    blessing_message_gu: str
    blessing_message_en: str
    hook_angle: str = ""
    share_cta: str = ""
    poll_question: str = ""
    mindset_tie_in: str = ""


# Pre-computed curated festival calendar for 2026-2027 (including dates in IST)
CURATED_FESTIVALS: Dict[str, Dict[str, str]] = {
    # 2026
    "2026-01-14": {
        "name": "Makar Sankranti / Uttarayan",
        "significance": "Festival of Sun transit, kites, joy, and open-road celebration",
        "theme": "Open road touring on Royal Enfield, sky full of kites, festive riding freedom",
        "headline": "Happy Makar Sankranti & Uttarayan!",
        "hi": "मकर संक्रांति और उत्तरायण की हार्दिक शुभकामनाएं! आपकी हर रॉयल एनफील्ड राइड पतंग की तरह नई ऊंचाइयों को छुए।",
        "gu": "મકર સંક્રાંતિ અને ઉત્તરાયણની હાર્દિક શુભકામનાઓ! તમારી રોયલ એન્ફિલ્ડ સવારી આકાશની જેમ અડીખમ અને તેજસ્વી રહે.",
        "en": "Wishing all Royal Enfield riders a high-flying and blessed Makar Sankranti & Uttarayan!",
    },
    "2026-01-26": {
        "name": "Republic Day",
        "significance": "National Pride, Constitution, and Brotherhood",
        "theme": "Tri-Color Royal Enfield rallies, patriotic pride, made like a gun",
        "headline": "Happy 77th Republic Day!",
        "hi": "गणतंत्र दिवस की हार्दिक शुभकामनाएं! भारत की शान, रॉयल एनफील्ड की पहचान। जय हिन्द!",
        "gu": "પ્રજાસત્તાક દિવસની હાર્દિક શુભકામનાઓ! મા ભોમની રક્ષા અને દેશનું ગૌરવ. જય હિન્દ!",
        "en": "Proudly celebrating the spirit of the nation with the timeless roar of Royal Enfield!",
    },
    "2026-02-15": {
        "name": "Maha Shivratri",
        "significance": "Day of Lord Shiva, strength, resilience, and unshakeable power",
        "theme": "Riding with the fierce resilience and calmness of Mahadev on your Royal Enfield",
        "headline": "Har Har Mahadev - Shubh Maha Shivratri!",
        "hi": "महाशिवरात्रि की मंगलमय शुभकामनाएं! देवाधिदेव महादेव की कृपा से आपकी हर यात्रा सुरक्षित और शक्तिशाली हो।",
        "gu": "મહાશિવરાત્રિની હાર્દિક શુભકામનાઓ! હર હર મહાદેવના આશીર્વાદથી તમારી યાત્રા સદાય મંગલમય રહે.",
        "en": "May Lord Shiva bless every mile of your journey with strength and fearlessness!",
    },
    "2026-03-03": {
        "name": "Holi (Holika Dahan)",
        "significance": "Victory of good over evil, bonfire of positivity",
        "theme": "Burning away obstacles, blessings for pure riding discipline",
        "headline": "Happy Holi & Holika Dahan!",
        "hi": "होलिका दहन और होली की शुभकामनाएं! बुराई पर अच्छाई की विजय, आपके जीवन में ऊर्जा और उमंग भरे।",
        "gu": "હોળી અને હોલિકા દહનની હાર્દિક શુભેચ્છાઓ! તમામ નકારાત્મકતા બળીને ભસ્મ થાય અને જીવન તેજસ્વી બને.",
        "en": "May the divine fire of Holi illuminate your roads with strength and prosperity!",
    },
    "2026-03-04": {
        "name": "Dhuleti (Festival of Colors)",
        "significance": "Vibrant colors, camaraderie, and joy",
        "theme": "Colorful roads, vibrant rides, and pure Royal Enfield brotherhood",
        "headline": "Happy Dhuleti - Festival of Colors!",
        "hi": "धुलेंडी की रंगबिरंगी शुभकामनाएं! आपकी रॉयल एनफील्ड के साथ हर सफर खुशियों के रंगों से सराबोर रहे।",
        "gu": "ધૂળેટી પર્વની હાર્દિક શુભેચ્છાઓ! રંગોના આ પાવન પર્વે તમારી દરેક સવારી રોમાંચક અને સુરક્ષિત રહે.",
        "en": "Add vibrant miles to your journey! Wishing everyone a colorful and thrilling Dhuleti!",
    },
    "2026-08-15": {
        "name": "Independence Day",
        "significance": "79 Years of Indian Freedom, Courage, and Unity",
        "theme": "Tricolor flags on Royal Enfield handle bars, salute to soldiers and pure freedom of the open road",
        "headline": "Happy Independence Day - Vande Mataram!",
        "hi": "स्वतंत्रता दिवस की हार्दिक शुभकामनाएं! तिरंगे की शान, रॉयल एनफील्ड की दहाड़। वन्दे मातरम्!",
        "gu": "સ્વાતંત્ર્ય દિવસની હાર્દિક શુભેચ્છાઓ! દેશની આઝાદી અને રોયલ રાઇડિંગનું અનોખું સ્વાભિમાન. વંદે માતરમ્!",
        "en": "Saluting the courage of our nation. Ride free, ride proud on your Royal Enfield!",
    },
    "2026-08-28": {
        "name": "Raksha Bandhan",
        "significance": "Sacred bond of protection and unconditional love",
        "theme": "Riding home to protect and celebrate with family; safety first on every ride",
        "headline": "Happy Raksha Bandhan!",
        "hi": "रक्षाबंधन की हार्दिक शुभकामनाएं! हर बहन की दुआ और रॉयल एनफील्ड की सुरक्षित राइड सदा आपके साथ रहे।",
        "gu": "રક્ષાબંધનની હાર્દિક શુભકામનાઓ! સુરક્ષિત સવારી અને પવિત્ર પ્રેમનો અતૂટ સંબંધ સદાય જળવાય રહે.",
        "en": "A promise of protection on every road. Wishing you a warm and safe Raksha Bandhan!",
    },
    "2026-09-04": {
        "name": "Krishna Janmashtami",
        "significance": "Birth of Lord Krishna, courage, divine righteousness, and celebration",
        "theme": "Divine joy, cruising into celebrations with pure devotion and thunderous thump",
        "headline": "Shubh Krishna Janmashtami!",
        "hi": "श्री कृष्ण जन्माष्टमी की हार्दिक शुभकामनाएं! भगवान श्री कृष्ण की कृपा से आपकी हर मंजिल सुगम हो। जय श्री कृष्णा!",
        "gu": "શ્રી કૃષ્ણ જન્માષ્ટમીની હાર્દિક શુભકામનાઓ! નંદ ઘેર આનંદ ભયો, જય કન્હૈયા લાલ કી!",
        "en": "May Lord Krishna steer your life and rides towards boundless happiness and success!",
    },
    "2026-09-05": {
        "name": "Nandotsav & Teachers' Day",
        "significance": "Celebration of Nandotsav (Dahi Handi) and reverence for masters & mentors",
        "theme": "Honoring the master mechanics and mentors of life; divine festive celebrations with Royal Enfield pride",
        "headline": "Shubh Nandotsav & Happy Teachers' Day!",
        "hi": "नंदोत्सव एवं शिक्षक दिवस की हार्दिक शुभकामनाएं! गुरुजनों और कारीगरों के हुनर को नमन, जिनके आशीर्वाद से हर सफर सफल होता है।",
        "gu": "નંદોત્સવ અને શિક્ષક દિવસની હાર્દિક શુભકામનાઓ! જીવનના સાચા ગુરુઓ અને મા ચામુંડાના આશીર્વાદ તમારી સાથે રહે.",
        "en": "Saluting the mentors who guide our journey, and celebrating the joyous spirit of Nandotsav with Royal Enfield power!",
    },
    "2026-09-14": {
        "name": "Ganesh Chaturthi",
        "significance": "Arrival of Lord Ganesha - Vighnaharta (Remover of Obstacles) and patron of new ventures",
        "theme": "Welcoming Bappa, praying for obstacle-free rides, blessing your motorcycle before every journey",
        "headline": "Ganpati Bappa Morya - Happy Ganesh Chaturthi!",
        "hi": "गणेश चतुर्थी की हार्दिक शुभकामनाएं! विघ्नहर्ता बाप्पा आपके हर सफर की रुकावटें दूर करें और आपकी रॉयल एनफील्ड हमेशा गरजती रहे।",
        "gu": "ગણેશ ચતુર્થીની હાર્દિક શુભકામનાઓ! ગણપતિ બાપ્પા મોરિયાના આશીર્વાદથી તમારો દરેક પ્રવાસ સુખમય અને નિર્વિઘ્ન રહે.",
        "en": "May Lord Ganesha remove every obstacle from your path and bless your Royal Enfield journeys!",
    },
    "2026-09-17": {
        "name": "Vishwakarma Puja & Jayanti",
        "significance": "Worship of Lord Vishwakarma - Divine Architect, Engineer, and God of Machines and Tools",
        "theme": "The ultimate festival for automobile workshops! Washing, garlanding, and tuning Royal Enfield engines and thanking the machines",
        "headline": "Shubh Vishwakarma Jayanti - Worship of Machines!",
        "hi": "विश्वकर्मा पूजा की हार्दिक शुभकामनाएं! मशीनों और औजारों के देव भगवान विश्वकर्मा आपके वाहन और कारीगरी को शक्ति प्रदान करें।",
        "gu": "વિશ્વકર્મા જયંતિની હાર્દિક શુભેચ્છાઓ! મશીન, ટેક્નોલોજી અને રોયલ એન્ફિલ્ડ એન્જિનના દેવ ભગવાન વિશ્વકર્મા સદાય સહાય રહે.",
        "en": "Dedicated to the machines we revere. Wishing all engineers, mechanics, and Royal Enfield riders a blessed Vishwakarma Puja!",
    },
    "2026-10-11": {
        "name": "Navratri Begins (Ghatasthapana)",
        "significance": "9 Days of Divine Shakti, Garba, devotion, and Maa Durga / Maa Chamunda worship",
        "theme": "Invoking Maa Chamunda's divine protection on every Royal Enfield rider and vehicle",
        "headline": "Jai Mata Di - Shubh Navratri!",
        "hi": "शारदीय नवरात्रि की पावन शुभकामनाएं! मां चामुंडा की कृपा से आपका जीवन और आपकी हर यात्रा शक्ति और सुरक्षा से परिपूर्ण हो।",
        "gu": "શુભ નવરાત્રિ! મા ચામુંડાના આશીર્વાદ તમારા પરિવાર અને તમારી રોયલ એન્ફિલ્ડ રાઇડ પર સદાય વરસતા રહે. જય માતાજી!",
        "en": "May Maa Chamunda grant you strength, fearless confidence, and supreme protection on every highway!",
    },
    "2026-10-20": {
        "name": "Dussehra & Vijayadashami (Vahan Puja)",
        "significance": "Victory of Truth, Shastra Puja (Weapons) and Vahan Puja (Vehicle Blessing)",
        "theme": "Traditional Vahan Puja for Royal Enfield motorcycles with marigold flowers, lemon, and vermilion swastik",
        "headline": "Shubh Vijayadashami & Auspicious Vahan Puja!",
        "hi": "विजयादशमी एवं वाहन पूजा की हार्दिक शुभकामनाएं! आपकी रॉयल एनफील्ड हमेशा विजय और गर्व का प्रतीक बने।",
        "gu": "દશેરા અને વાહન પૂજનની હાર્દિક શુભેચ્છાઓ! અસત્ય પર સત્યનો વિજય અને તમારી રોયલ એન્ફિલ્ડની અજેય સવારી.",
        "en": "Happy Dussehra & Blessed Vahan Puja! Celebrate the timeless triumph of courage with Royal Enfield!",
    },
    "2026-11-06": {
        "name": "Dhanteras (Dhantrayodashi)",
        "significance": "Day of Wealth, Health (Lord Dhanvantari), and Auspicious Vehicle Buying & Upgrades",
        "theme": "Upgrading genuine Royal Enfield parts, servicing, and celebrating prosperity on two wheels",
        "headline": "Shubh Dhanteras - Prosperity & Power!",
        "hi": "धनतेरस की हार्दिक शुभकामनाएं! मां लक्ष्मी और भगवान धन्वंतरि की कृपा से आपके घर में समृद्धि और वाहन में उत्तम ऊर्जा बनी रहे।",
        "gu": "ધનતેરસની હાર્દિક શુભકામનાઓ! આપના જીવનમાં સુખ-સમૃદ્ધિ વધે અને રોયલ એન્ફિલ્ડ રાઇડ સદાય શ્રેષ્ઠ રહે.",
        "en": "May Dhanteras bring boundless prosperity, good health, and pristine performance to your ride!",
        "mindset_tie_in": "True wealth begins with health and daily discipline.",
        "poll_question": "What matters most to protect this year?",
    },
    "2026-11-08": {
        "name": "Diwali / Deepawali",
        "significance": "Festival of Lights, Victory of Light over Darkness, and Divine Blessings",
        "theme": "Illuminating your journeys with festive lights, shining chrome, and unshakeable Royal Enfield power",
        "headline": "Happy Diwali - Shubh Deepawali!",
        "hi": "दीपावली की हार्दिक शुभकामनाएं! दीपों का यह पावन पर्व आपके जीवन और हर सफर को खुशियों के उजाले से भर दे।",
        "gu": "દિવાળીની હાર્દિક શુભેચ્છાઓ! રોશનીના આ મહાપર્વે આપનું અને આપના પરિવારનું જીવન સુખ, શાંતિ અને સમૃદ્ધિથી ઝળહળે.",
        "en": "Wishing you and your family a luminous, prosperous, and thrilling Diwali!",
        "mindset_tie_in": "One steady diya defeats a room full of darkness — start with one small daily habit.",
        "poll_question": "Which habit are you lighting up this Diwali?",
    },
    "2026-11-09": {
        "name": "Gujarati New Year (Bestu Varas / Saal Mubarak)",
        "significance": "Auspicious New Year, fresh beginnings, prosperity, and blessings of elders & deities",
        "theme": "Starting the New Year with Maa Chamunda's blessings and a well-tuned Royal Enfield engine",
        "headline": "Nutan Varshabhinandan - Saal Mubarak!",
        "hi": "नूतन वर्षाभिनंदन! नया साल आपके जीवन में नई ऊर्जा, उत्तम स्वास्थ्य और सुरक्षित यात्राएं लेकर आए।",
        "gu": "નૂતન વર્ષાભિનંદન! નવું વર્ષ આપના માટે સુખ, શાંતિ, સમૃદ્ધિ અને સદાબહાર સવારીઓ લઈને આવે એવી મા ચામુંડાના ચરણોમાં પ્રાર્થના. સાલ મુબારક!",
        "en": "Saal Mubarak & Happy New Year! May this new chapter bring unshakeable milestones and memorable tours on your Royal Enfield!",
    },
    "2026-11-10": {
        "name": "Bhai Dooj",
        "significance": "Celebrating brotherly protection, love, and family warmth",
        "theme": "Brotherhood, festive family road trips on Royal Enfield",
        "headline": "Happy Bhai Dooj!",
        "hi": "भाई दूज की हार्दिक शुभकामनाएं! भाई-बहन के इस पावन पर्व पर आपकी हर यात्रा प्रेम और सुरक्षा से भरी हो।",
        "gu": "ભાઈબીજની હાર્દિક શુભકામનાઓ! ભાઈ-બહેનના અતૂટ પ્રેમ અને સુરક્ષાનું આ પાવન પર્વ સદાય ઉજ્વળ રહે.",
        "en": "Celebrating the enduring bond of protection and brotherhood on every road!",
    },
    "2026-11-14": {
        "name": "Labh Pancham",
        "significance": "Auspicious day for opening shops, workshops, businesses, and initiating work",
        "theme": "Chamunda Automobile workshop opening with divine puja, ready to serve all Royal Enfield riders",
        "headline": "Shubh Labh Pancham!",
        "hi": "लाभ पंचम की हार्दिक शुभकामनाएं! आपके व्यापार और जीवन में निरंतर लाभ और बरकत बनी रहे।",
        "gu": "લાભ પાંચમની હાર્દિક શુભેચ્છાઓ! ધંધા-રોજગારમાં અવિરત પ્રગતિ થાય અને મા ચામુંડાના આશીર્વાદ સદાય રહે.",
        "en": "Wishing everyone prosperity and growth on the auspicious occasion of Labh Pancham!",
    },
    "2026-12-25": {
        "name": "Christmas Day",
        "significance": "Celebration of peace, generosity, gratitude, and joyful togetherness",
        "theme": "Winter morning coastal and highway rides spreading warmth and goodwill",
        "headline": "Merry Christmas - Peace & Joy!",
        "hi": "क्रिसमस की हार्दिक शुभकामनाएं! आपके जीवन और हर यात्रा में शांति, प्रेम और खुशियां बनी रहें।",
        "gu": "નાતાલ પર્વની હાર્દિક શુભકામનાઓ! શાંતિ, પ્રેમ અને સદભાવના સાથે દરેક સફર મંગલમય રહે.",
        "en": "Wishing you peace, warmth, gratitude, and safe winter journeys this Christmas!",
        "mindset_tie_in": "Gratitude turns ordinary mornings into peaceful momentum.",
    },
    # 2027
    "2027-01-01": {
        "name": "New Year 2027",
        "significance": "Fresh Year, new aspirations, new highways, and new adventures",
        "theme": "New year riding resolutions, long tours, and top-tier Royal Enfield maintenance",
        "headline": "Happy New Year 2027!",
        "hi": "नव वर्ष 2027 की हार्दिक शुभकामनाएं! नई मंजिलें, नए रास्ते और रॉयल एनफील्ड के साथ नए रोमांचक सफर!",
        "gu": "નવા વર્ષ 2027 ની હાર્દિક શુભકામનાઓ! નવી સવારીઓ, નવી મંજિલો અને રોયલ અંદાજ.",
        "en": "Wishing all riders an adventurous and triumphant New Year 2027!",
        "hook_angle": "Most New Year promises fade by Feb — here is the quiet 2027 rule that lasts.",
        "mindset_tie_in": "Build systems in January instead of chasing temporary motivation.",
        "poll_question": "What is your #1 focus for 2027?",
    },
    "2027-01-14": {
        "name": "Makar Sankranti / Uttarayan 2027",
        "significance": "Festival of Sun transit, kites, joy, and open-road celebration",
        "theme": "Open road touring on Royal Enfield, festive riding freedom",
        "headline": "Happy Makar Sankranti 2027!",
        "hi": "मकर संक्रांति की हार्दिक शुभकामनाएं! आपकी हर यात्रा नई ऊर्जा से भरपूर हो।",
        "gu": "મકર સંક્રાંતિ અને ઉત્તરાયણની હાર્દિક શુભકામનાઓ!",
        "en": "Wishing all Royal Enfield riders a soaring Makar Sankranti!",
        "mindset_tie_in": "Kite flying teaches patience and steady tension — just like deep focus.",
        "poll_question": "Uttarayan morning: rooftops or highway ride?",
    },
    "2027-01-26": {
        "name": "Republic Day",
        "significance": "78th Republic Day celebrating constitutional values, unity, and responsibility",
        "theme": "Patriotic discipline, brotherhood, and proud Indian motorcycling heritage",
        "headline": "Happy 78th Republic Day!",
        "hi": "78वें गणतंत्र दिवस की हार्दिक शुभकामनाएं! अनुशासन, एकता और देशप्रेम की भावना सदा बनी रहे। जय हिन्द!",
        "gu": "78મા પ્રજાસત્તાક દિવસની હાર્દિક શુભકામનાઓ! એકતા, શિસ્ત અને દેશભક્તિ સાથે ગૌરવમય સવારી. જય હિન્દ!",
        "en": "Celebrating our Constitution, unity, and quiet daily discipline on the 78th Republic Day!",
        "mindset_tie_in": "Self-discipline is the everyday form of nation building.",
    },
    "2027-02-11": {
        "name": "Vasant Panchami",
        "significance": "Auspicious day of Maa Saraswati, knowledge, creativity, and fresh spring focus",
        "theme": "Mastery of craft, learning, and mindful precision on every journey",
        "headline": "Shubh Vasant Panchami!",
        "hi": "बसंत पंचमी की हार्दिक शुभकामनाएं! मां सरस्वती के आशीर्वाद से ज्ञान, कला और अनुशासन में वृद्धि हो।",
        "gu": "વસંત પંચમીની હાર્દિક શુભકામનાઓ! મા સરસ્વતીની કૃપાથી જ્ઞાન, સમજ અને એકાગ્રતા સદાય વધે.",
        "en": "May Vasant Panchami bring clarity of mind, lifelong learning, and creative momentum!",
        "mindset_tie_in": "Protect your morning attention — wisdom grows in calm spaces.",
    },
    "2027-03-06": {
        "name": "Maha Shivratri",
        "significance": "Sacred night of Lord Shiva — stillness, inner strength, and unwavering resilience",
        "theme": "Calm strength and fearless poise under every road condition",
        "headline": "Har Har Mahadev - Shubh Maha Shivratri!",
        "hi": "महाशिवरात्रि की मंगलमय शुभकामनाएं! देवाधिदेव महादेव की कृपा से जीवन में शक्ति, शांति और अडिग साहस बना रहे।",
        "gu": "મહાશિવરાત્રિની હાર્દિક શુભકામનાઓ! હર હર મહાદેવના આશીર્વાદથી તમારી દરેક સફર મંગલમય અને શક્તિશાળી રહે.",
        "en": "May Lord Shiva bless you with unshakeable calm, inner strength, and fearless focus!",
        "hook_angle": "Strength is not noise — Shivratri reminds us of calm stillness under pressure.",
        "mindset_tie_in": "Stillness before action is the ultimate mental resilience.",
    },
    "2027-03-10": {
        "name": "Eid-ul-Fitr",
        "significance": "Celebration of gratitude, self-discipline after Ramadan, generosity, and harmony",
        "theme": "Brotherhood, shared warmth, and celebrating disciplined perseverance together",
        "headline": "Eid Mubarak - Peace & Gratitude!",
        "hi": "ईद मुबारक! त्याग, संयम और भाईचारे का यह पावन पर्व आपके परिवार में खुशियां और अमन लेकर आए।",
        "gu": "ઈદ મુબારક! સંયમ, કરુણા અને ભાઈચારાનું આ પાવન પર્વ આપના જીવનમાં સુખ-શાંતિ લાવે.",
        "en": "Eid Mubarak! Wishing warmth, gratitude, good health, and harmony to you and your loved ones.",
        "mindset_tie_in": "A month of deliberate restraint proves how strong your willpower truly is.",
    },
    "2027-03-21": {
        "name": "Holi (Holika Dahan)",
        "significance": "Victory of positive resolve over negativity and old habits",
        "theme": "Letting go of old excuses and lighting up fresh riding discipline",
        "headline": "Shubh Holika Dahan!",
        "hi": "होलिका दहन की हार्दिक शुभकामनाएं! आइए आलस्य और नकारात्मकता को छोड़ें और सकारात्मक ऊर्जा का स्वागत करें।",
        "gu": "હોલિકા દહનની હાર્દિક શુભેચ્છાઓ! નકારાત્મકતા દૂર થાય અને જીવનમાં નવી ઊર્જાનો સંચાર થાય.",
        "en": "Release old doubts this Holika Dahan and step forward with clarity and courage!",
        "mindset_tie_in": "Burn one draining habit today to make space for lasting energy.",
    },
    "2027-03-22": {
        "name": "Dhuleti (Festival of Colors)",
        "significance": "Joyful celebration of colors, community warmth, and renewed energy",
        "theme": "Vibrant community rides, safe celebration, and lasting brotherhood",
        "headline": "Happy Dhuleti - Festival of Colors!",
        "hi": "धुलेंडी की रंगबिरंगी शुभकामनाएं! आपका हर दिन उत्साह, स्वास्थ्य और खुशियों के रंगों से भरा रहे।",
        "gu": "ધૂળેટી પર્વની હાર્દિક શુભેચ્છાઓ! રંગોના આ પાવન પર્વે આપનું જીવન અને સવારીઓ ખુશીઓથી છલકાય.",
        "en": "Wishing everyone a vibrant, joyful, and safe Dhuleti filled with warmth and brotherhood!",
    },
    "2027-04-07": {
        "name": "Chaitra Navratri / Gudi Padwa",
        "significance": "Auspicious beginning of the lunar spring cycle and nine days of disciplined devotion",
        "theme": "Fresh starts, inner resolve, and well-prepared machines for the season ahead",
        "headline": "Shubh Chaitra Navratri & Gudi Padwa!",
        "hi": "चैत्र नवरात्रि और गुड़ी पड़वा की हार्दिक शुभकामनाएं! शक्ति और नई शुरुआत का यह पर्व आपके जीवन में प्रगति लाए।",
        "gu": "ચૈત્ર નવરાત્રિ અને ગુડી પડવાની હાર્દિક શુભકામનાઓ! મા ચામુંડાની કૃપાથી નવો અધ્યાય શુભ અને સમૃદ્ધ રહે.",
        "en": "Celebrating fresh beginnings, inner discipline, and nine days of strength and gratitude!",
        "mindset_tie_in": "Nine focused days can reset an entire quarter.",
    },
    "2027-04-15": {
        "name": "Ram Navami",
        "significance": "Birth of Lord Rama — dharma, quiet duty, steady composure, and noble character",
        "theme": "Riding with honor, patience, and steadfast principles on every road",
        "headline": "Shubh Ram Navami!",
        "hi": "श्री राम नवमी की हार्दिक शुभकामनाएं! मर्यादा, धैर्य और सत्यनिष्ठा के पथ पर हर यात्रा सफल और मंगलमय हो।",
        "gu": "શ્રી રામ નવમીની હાર્દિક શુભકામનાઓ! ધૈર્ય, મર્યાદા અને સદ્ગુણો સાથે તમારું જીવન તેજસ્વી બને.",
        "en": "May Ram Navami inspire steadiness, duty, and calm character in every choice you make!",
        "hook_angle": "True mastery is staying calm when everything tests your patience — the lesson of Ram Navami.",
        "mindset_tie_in": "Integrity in small moments builds unshakeable self-respect.",
    },
    "2027-04-20": {
        "name": "Hanuman Jayanti",
        "significance": "Celebration of Lord Hanuman — fearless strength, humility, and selfless focus",
        "theme": "Unstoppable stamina, courage, and humble service behind every dependable machine",
        "headline": "Shubh Hanuman Jayanti - Jai Bajrangbali!",
        "hi": "हनुमान जयंती की हार्दिक शुभकामनाएं! बल, बुद्धि और अटूट साहस से आपकी हर मुश्किल आसान और हर यात्रा सुरक्षित हो।",
        "gu": "હનુમાન જયંતિની હાર્દિક શુભકામનાઓ! બળ, બુદ્ધિ અને અતૂટ શ્રદ્ધા સાથે આપની દરેક સફર સુરક્ષિત રહે.",
        "en": "May Hanuman Jayanti fill your path with quiet courage, steady endurance, and humility!",
        "mindset_tie_in": "Power without humility fades; disciplined service endures.",
    },
    "2027-05-09": {
        "name": "Akshaya Tritiya",
        "significance": "Day of enduring abundance and auspicious beginnings that never diminish",
        "theme": "Investing in genuine quality, routine care, and long-term machine longevity",
        "headline": "Shubh Akshaya Tritiya!",
        "hi": "अक्षय तृतीया की हार्दिक शुभकामनाएं! सच्ची मेहनत, उत्तम स्वास्थ्य और निरंतर समृद्धि आपके जीवन में सदैव बनी रहे।",
        "gu": "અક્ષય તૃતીયાની હાર્દિક શુભકામનાઓ! સતત પ્રગતિ, શુભ શરૂઆત અને અખૂટ સમૃદ્ધિ આપના જીવનમાં રહે.",
        "en": "Wishing you enduring prosperity, wise habits, and compounding blessings on Akshaya Tritiya!",
        "mindset_tie_in": "Small compounding habits never depreciate.",
    },
    "2027-05-20": {
        "name": "Buddha Purnima",
        "significance": "Enlightenment of Gautama Buddha — mindfulness, clarity, and peaceful awareness",
        "theme": "Unhurried presence on open highways and calm breathing through busy days",
        "headline": "Happy Buddha Purnima - Peace & Clarity!",
        "hi": "बुद्ध पूर्णिमा की हार्दिक शुभकामनाएं! शांत मन, स्पष्ट सोच और करुणा से आपका जीवन प्रकाशित रहे।",
        "gu": "બુદ્ધ પૂર્ણિમાની હાર્દિક શુભકામનાઓ! શાંત મન અને સકારાત્મક વિચારોથી આપનો દરેક દિવસ ઉજ્જવળ બને.",
        "en": "May Buddha Purnima remind you to slow down, breathe deeply, and walk with clarity!",
        "mindset_tie_in": "Control your attention before trying to control the world.",
    },
    "2027-07-05": {
        "name": "Rath Yatra (Ashadhi Bij)",
        "significance": "Sacred chariot procession symbolizing forward movement, devotion, and community",
        "theme": "Steady collective journeys and Kutchi New Year blessings in Gujarat",
        "headline": "Jay Jagannath - Shubh Rath Yatra & Ashadhi Bij!",
        "hi": "रथ यात्रा की हार्दिक शुभकामनाएं! भगवान जगन्नाथ की कृपा से आपका जीवन सही दिशा और सुख-शांति की ओर आगे बढ़े।",
        "gu": "જય જગન્નાથ! રથયાત્રા અને અષાઢી બીજની હાર્દિક શુભકામનાઓ! આપની જીવનયાત્રા મંગલમય રહે.",
        "en": "Wishing blessings of forward momentum, harmony, and safe journeys on Rath Yatra & Ashadhi Bij!",
    },
    "2027-07-18": {
        "name": "Guru Purnima",
        "significance": "Honoring teachers, mentors, and master craftsmen who dispel ignorance",
        "theme": "Gratitude to mentors, riding elders, and skilled mechanics who keep machines healthy",
        "headline": "Shubh Guru Purnima!",
        "hi": "गुरु पूर्णिमा की हार्दिक शुभकामनाएं! जिन गुरुओं और मार्गदर्शकों ने हमें सही राह दिखाई, उन सभी को शत-शत नमन।",
        "gu": "ગુરુ પૂર્ણિમાની હાર્દિક શુભકામનાઓ! જીવનને સાચી દિશા આપનાર દરેક ગુરુ અને માર્ગદર્શકને વંદન.",
        "en": "Honoring every teacher, mentor, and quiet guide who turns confusion into clarity!",
        "mindset_tie_in": "One honest mentor saves years of wandering.",
        "share_cta": "Send this note of gratitude to a mentor who changed your path.",
    },
    "2027-08-15": {
        "name": "Independence Day",
        "significance": "80th Anniversary of Indian Independence — freedom, courage, and unity",
        "theme": "Tricolor rides, open roads, and pride in responsible freedom",
        "headline": "Happy Independence Day - Vande Mataram!",
        "hi": "स्वतंत्रता दिवस की हार्दिक शुभकामनाएं! तिरंगे की शान, अनुशासन और देश के प्रति जिम्मेदारी सदा बनी रहे। वन्दे मातरम्!",
        "gu": "સ્વાતંત્ર્ય દિવસની હાર્દિક શુભેચ્છાઓ! આઝાદીનું ગૌરવ અને રાષ્ટ્ર પ્રત્યેની ફરજ સદાય જળવાય રહે. વંદે માતરમ્!",
        "en": "Saluting 80 years of freedom, courage, and unity. Ride free, ride responsibly!",
        "mindset_tie_in": "Freedom stays strong when paired with personal responsibility.",
    },
    "2027-08-17": {
        "name": "Raksha Bandhan",
        "significance": "Sacred bond of protection, trust, and unconditional family love",
        "theme": "Safe rides home to celebrate family bonds and everyday care",
        "headline": "Happy Raksha Bandhan!",
        "hi": "रक्षाबंधन की हार्दिक शुभकामनाएं! विश्वास, सुरक्षा और भाई-बहन का यह पावन बंधन सदैव मजबूत बना रहे।",
        "gu": "રક્ષાબંધનની હાર્દિક શુભકામનાઓ! સુરક્ષિત સવારી અને પવિત્ર પ્રેમનો અતૂટ સંબંધ સદાય જળવાય રહે.",
        "en": "Celebrating trust, protection, and the bonds that keep us grounded!",
        "share_cta": "Share this wish with the sibling who always has your back.",
    },
    "2027-08-25": {
        "name": "Krishna Janmashtami",
        "significance": "Birth of Lord Krishna — wisdom of the Gita, fearless poise, and steady action",
        "theme": "Focusing on craft and effort without anxiety over outcomes",
        "headline": "Shubh Krishna Janmashtami!",
        "hi": "श्री कृष्ण जन्माष्टमी की हार्दिक शुभकामनाएं! गीता के ज्ञान, साहस और प्रेम से आपकी हर मंजिल सुगम हो। जय श्री कृष्णा!",
        "gu": "શ્રી કૃષ્ણ જન્માષ્ટમીની હાર્દિક શુભકામનાઓ! નંદ ઘેર આનંદ ભયો, જય કન્હૈયા લાલ કી!",
        "en": "May Lord Krishna guide your effort with steady wisdom, joy, and courage!",
        "hook_angle": "Do the work with full focus — release the panic about results. The timeless Janmashtami rule.",
        "mindset_tie_in": "Action over outcome anxiety — the core habit behind every breakthrough.",
    },
    "2027-09-04": {
        "name": "Ganesh Chaturthi",
        "significance": "Arrival of Lord Ganesha — Vighnaharta (Remover of Obstacles) and wise beginnings",
        "theme": "Obstacle-free rides, mindful preparation, and fresh auspicious ventures",
        "headline": "Ganpati Bappa Morya - Happy Ganesh Chaturthi!",
        "hi": "गणेश चतुर्थी की हार्दिक शुभकामनाएं! विघ्नहर्ता बाप्पा आपके जीवन और हर यात्रा की सभी बाधाएं दूर करें।",
        "gu": "ગણેશ ચતુર્થીની હાર્દિક શુભકામનાઓ! ગણપતિ બાપ્પા મોરિયાના આશીર્વાદથી દરેક કાર્ય નિર્વિઘ્ન પાર પડે.",
        "en": "May Lord Ganesha clear every obstacle and bless your new beginnings with wisdom!",
    },
    "2027-09-17": {
        "name": "Vishwakarma Puja & Jayanti",
        "significance": "Worship of Lord Vishwakarma — Divine Architect, Engineer, and God of Machines and Tools",
        "theme": "Honoring tools, workshops, genuine spare parts, and meticulous Royal Enfield care",
        "headline": "Shubh Vishwakarma Jayanti - Worship of Machines!",
        "hi": "विश्वकर्मा पूजा की हार्दिक शुभकामनाएं! मशीनों और औजारों के देव भगवान विश्वकर्मा आपकी कारीगरी और वाहन को उत्तम शक्ति प्रदान करें।",
        "gu": "વિશ્વકર્મા જયંતિની હાર્દિક શુભેચ્છાઓ! મશીન, ટેક્નોલોજી અને રોયલ એન્ફિલ્ડ એન્જિનના દેવ ભગવાન વિશ્વકર્મા સદાય સહાય રહે.",
        "en": "Honoring the tools, engineers, mechanics, and machines we rely on every day!",
        "mindset_tie_in": "Respect your tools and routines — maintenance beats repair every time.",
    },
    "2027-09-30": {
        "name": "Sharad Navratri Begins (Ghatasthapana)",
        "significance": "Nine nights of Divine Shakti, Garba, discipline, and Maa Durga / Maa Chamunda worship",
        "theme": "Invoking Maa Chamunda's protection, vitality, and fearless focus",
        "headline": "Jai Mata Di - Shubh Navratri!",
        "hi": "शारदीय नवरात्रि की पावन शुभकामनाएं! मां चामुंडा की कृपा से आपका जीवन और हर यात्रा शक्ति और सुरक्षा से परिपूर्ण हो।",
        "gu": "શુભ નવરાત્રિ! મા ચામુંડાના આશીર્વાદ તમારા પરિવાર અને તમારી દરેક સવારી પર સદાય વરસતા રહે. જય માતાજી!",
        "en": "May Maa Chamunda bless you with strength, devotion, and safe journeys across all nine nights!",
    },
    "2027-10-02": {
        "name": "Gandhi Jayanti",
        "significance": "Honoring Mahatma Gandhi — truth, simplicity, self-mastery, and quiet consistency",
        "theme": "Simplicity, patience, and everyday discipline on Gujarat roads",
        "headline": "Remembering Bapu - Happy Gandhi Jayanti!",
        "hi": "गांधी जयंती पर सत्य, अहिंसा और आत्मअनुशासन के मार्ग को नमन। स्वच्छ, शांत और सकारात्मक जीवन की शुभकामनाएं।",
        "gu": "ગાંધી જયંતિ નિમિત્તે સત્ય, સાદગી અને આત્મશિસ્તના મૂલ્યોને વંદન.",
        "en": "Consistency, simplicity, and self-mastery — timeless lessons honored this Gandhi Jayanti.",
    },
    "2027-10-09": {
        "name": "Dussehra & Vijayadashami (Vahan Puja)",
        "significance": "Victory of Truth, Shastra Puja, and Auspicious Vahan Puja (Vehicle Blessing)",
        "theme": "Traditional Vahan Puja for Royal Enfield motorcycles with marigold garlands and gratitude",
        "headline": "Shubh Vijayadashami & Auspicious Vahan Puja!",
        "hi": "विजयादशमी एवं वाहन पूजा की हार्दिक शुभकामनाएं! सत्य और साहस की विजय तथा आपकी हर यात्रा मंगलमय हो।",
        "gu": "દશેરા અને વાહન પૂજનની હાર્દિક શુભેચ્છાઓ! અસત્ય પર સત્યનો વિજય અને તમારી રોયલ એન્ફિલ્ડની અજેય સવારી.",
        "en": "Happy Dussehra & Blessed Vahan Puja! Celebrate courage, care, and positive triumph!",
        "mindset_tie_in": "Real victory is conquering hesitation inside your own mind.",
    },
    "2027-10-27": {
        "name": "Dhanteras (Dhantrayodashi)",
        "significance": "Day of Wealth, Health (Lord Dhanvantari), and Auspicious Upgrades & Maintenance",
        "theme": "Upgrading genuine Royal Enfield parts, servicing, and celebrating health and prosperity",
        "headline": "Shubh Dhanteras - Health & Prosperity!",
        "hi": "धनतेरस की हार्दिक शुभकामनाएं! मां लक्ष्मी और भगवान धन्वंतरि की कृपा से आपके घर में उत्तम स्वास्थ्य और समृद्धि बनी रहे।",
        "gu": "ધનતેરસની હાર્દિક શુભકામનાઓ! આપના જીવનમાં ઉત્તમ આરોગ્ય, સુખ અને સમૃદ્ધિ સદાય વધે.",
        "en": "May Dhanteras bring lasting health, clarity, prosperity, and dependable journeys!",
        "mindset_tie_in": "Health is the first wealth — protect sleep, movement, and calm.",
    },
    "2027-10-29": {
        "name": "Diwali / Deepawali",
        "significance": "Festival of Lights, Victory of Light over Darkness, and Family Gratitude",
        "theme": "Illuminating journeys with gratitude, clean chrome, and renewed hope",
        "headline": "Happy Diwali - Shubh Deepawali!",
        "hi": "दीपावली की हार्दिक शुभकामनाएं! दीपों का यह पावन पर्व आपके जीवन और हर सफर को नई रोशनी से भर दे।",
        "gu": "દિવાળીની હાર્દિક શુભેચ્છાઓ! રોશનીના આ મહાપર્વે આપનું અને આપના પરિવારનું જીવન સુખ-શાંતિથી ઝળહળે.",
        "en": "Wishing you and your family a peaceful, luminous, and prosperous Diwali 2027!",
        "mindset_tie_in": "Even the smallest steady habit pushes back darkness.",
    },
    "2027-10-30": {
        "name": "Gujarati New Year (Bestu Varas / Saal Mubarak)",
        "significance": "Vikram Samvat 2084 fresh beginnings, family blessings, and renewed purpose",
        "theme": "Starting Vikram Samvat 2084 with Maa Chamunda's blessings and a fresh routine",
        "headline": "Nutan Varshabhinandan - Saal Mubarak!",
        "hi": "नूतन वर्षाभिनंदन! विक्रम संवत 2084 आपके जीवन में नई ऊर्जा, स्वास्थ्य और सुरक्षित यात्राएं लेकर आए।",
        "gu": "નૂતન વર્ષાભિનંદન! વિક્રમ સંવત 2084 આપના માટે સુખ, શાંતિ, સમૃદ્ધિ અને મંગલમય સવારીઓ લઈને આવે. સાલ મુબારક!",
        "en": "Saal Mubarak! Wishing you steady progress, peace, and memorable miles in Vikram Samvat 2084!",
    },
    "2027-10-31": {
        "name": "Bhai Dooj (Bhai Beej)",
        "significance": "Celebrating brotherly protection, love, and family warmth",
        "theme": "Family warmth, protection, and gratitude on every journey",
        "headline": "Happy Bhai Dooj!",
        "hi": "भाई दूज की हार्दिक शुभकामनाएं! भाई-बहन के इस पावन पर्व पर आपकी हर यात्रा प्रेम और सुरक्षा से भरी हो।",
        "gu": "ભાઈબીજની હાર્દિક શુભકામનાઓ! ભાઈ-બહેનના અતૂટ પ્રેમ અને સુરક્ષાનું આ પાવન પર્વ સદાય ઉજ્જવળ રહે.",
        "en": "Celebrating enduring warmth, protection, and brotherhood this Bhai Dooj!",
    },
    "2027-11-03": {
        "name": "Labh Pancham",
        "significance": "Auspicious day for opening workshops, businesses, and disciplined new work",
        "theme": "Chamunda Automobile workshop reopening with puja and dedication to riders",
        "headline": "Shubh Labh Pancham!",
        "hi": "लाभ पंचम की हार्दिक शुभकामनाएं! आपके कार्य, व्यापार और जीवन में निरंतर प्रगति और बरकत बनी रहे।",
        "gu": "લાભ પાંચમની હાર્દિક શુભેચ્છાઓ! ધંધા-રોજગારમાં અવિરત પ્રગતિ થાય અને મા ચામુંડાના આશીર્વાદ સદાય રહે.",
        "en": "Wishing consistent growth, honest craft, and fruitful beginnings on Labh Pancham!",
    },
    "2027-11-14": {
        "name": "Guru Nanak Jayanti & Dev Diwali",
        "significance": "Honoring Guru Nanak Dev Ji's teachings of humility, honest work, and shared service",
        "theme": "Service, humility, calm roads, and lighting diyas of gratitude",
        "headline": "Shubh Gurpurab & Dev Diwali!",
        "hi": "गुरु नानक जयंती और देव दीपावली की हार्दिक शुभकामनाएं! सेवा, ईमानदारी और शांति की रोशनी सदा बनी रहे।",
        "gu": "ગુરુ નાનક જયંતિ અને દેવ દિવાળીની હાર્દિક શુભકામનાઓ! સેવા, સદ્ભાવના અને શાંતિનો પ્રકાશ સદાય રહે.",
        "en": "Wishing peace, honest work, and gratitude on Guru Nanak Jayanti & Dev Diwali!",
    },
    "2027-12-25": {
        "name": "Christmas Day",
        "significance": "Celebration of peace, generosity, gratitude, and joyful togetherness",
        "theme": "Peaceful winter morning rides, reflection, and sharing kindness",
        "headline": "Merry Christmas - Peace & Joy!",
        "hi": "क्रिसमस की हार्दिक शुभकामनाएं! आपके जीवन और हर यात्रा में शांति, प्रेम और खुशियां बनी रहें।",
        "gu": "નાતાલ પર્વની હાર્દિક શુભકામનાઓ! શાંતિ, પ્રેમ અને સદભાવના સાથે દરેક સફર મંગલમય રહે.",
        "en": "Wishing you peace, gratitude, and warm moments with family this Christmas!",
    },
}


class FestivalDetector:
    """
    Detects Indian, Hindu, and Gujarati festivals for today or any given date.
    Uses pre-computed calendar + live Gemini AI evaluator for complete accuracy.
    """

    def __init__(self, api_key: Optional[str] = None, model_name: Optional[str] = None):
        self.api_key = api_key or config.GEMINI_API_KEY
        self.model_name = model_name or config.GEMINI_MODEL
        self.history_file = HISTORY_FILE
        self.history_file.parent.mkdir(parents=True, exist_ok=True)

    def _read_history(self) -> Dict[str, Any]:
        if not self.history_file.exists():
            return {}
        try:
            with open(self.history_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def is_campaign_posted(self, date_str: str, festival_name: str) -> bool:
        """Checks if a campaign for this festival has already been posted on this date."""
        history = self._read_history()
        key = f"{date_str}::{festival_name.lower().strip()}"
        return key in history

    def mark_campaign_posted(
        self, date_str: str, festival_name: str, media_paths: List[str]
    ) -> None:
        """Records a successful campaign run to prevent duplicate posts."""
        history = self._read_history()
        key = f"{date_str}::{festival_name.lower().strip()}"
        history[key] = {
            "date": date_str,
            "festival": festival_name,
            "posted_at": datetime.datetime.now().isoformat(),
            "media_files": [str(p) for p in media_paths],
            "status": "PUBLISHED",
        }
        try:
            with open(self.history_file, "w", encoding="utf-8") as f:
                json.dump(history, f, indent=2)
            logger.info(f"✅ Recorded festival campaign completion for {festival_name} on {date_str}")
        except Exception as e:
            logger.warning(f"Could not update festival history: {e}")

    def query_gemini_for_festival(self, date_str: str) -> Optional[FestivalInfo]:
        """Queries Gemini using candidate model cascade to detect any unlisted festival for a given date."""
        if not self.api_key:
            return None

        prompt = f"""
You are an expert on Indian festivals, Hindu Panchang, Gujarati cultural events, and national celebrations.
Evaluate the date: {date_str}.

Is this date a recognized festival, auspicious day, Jayanti, or celebration in India (especially Gujarat/North India)?
For example: Vishwakarma Puja, Navratri, Dussehra, Dhanteras, Diwali, Ganesh Chaturthi, Janmashtami, Maha Shivratri, Makar Sankranti, Raksha Bandhan, Guru Purnima, Republic Day, Independence Day, etc.

Return ONLY a valid JSON object matching this schema:
{{
  "is_festival": true,
  "festival_name": "Official Name of Festival",
  "significance": "Brief cultural significance",
  "motorcycle_theme": "How this relates to vehicle blessing, machinery reverence, Royal Enfield touring, or rider brotherhood",
  "greeting_headline": "Happy [Festival Name]!",
  "blessing_message_hi": "Festive blessing in clean Hindi wishing happiness, safe riding, and machine blessings",
  "blessing_message_gu": "Festive blessing in clean Gujarati wishing happiness, safe riding, and machine blessings",
  "blessing_message_en": "Festive blessing in English",
  "hook_angle": "Optional 1-line scroll-stopping hook (<110 chars)",
  "share_cta": "Optional natural share/save CTA (zero engagement bait)",
  "poll_question": "Optional short 50/50 Story poll question",
  "mindset_tie_in": "Optional discipline/mindset reflection tied to the festival"
}}

If it is an ordinary day with no notable festival or celebration, return:
{{
  "is_festival": false,
  "festival_name": "",
  "significance": "",
  "motorcycle_theme": "",
  "greeting_headline": "",
  "blessing_message_hi": "",
  "blessing_message_gu": "",
  "blessing_message_en": "",
  "hook_angle": "",
  "share_cta": "",
  "poll_question": "",
  "mindset_tie_in": ""
}}
"""
        from google import genai
        client = genai.Client(api_key=self.api_key)
        candidate_models = get_candidate_models(preferred=self.model_name, tier="hydrogen")

        for model in candidate_models:
            try:
                res = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config={"response_mime_type": "application/json", "temperature": 0.2},
                )
                data = json.loads(res.text)
                if data.get("is_festival") and data.get("festival_name"):
                    data["date_str"] = date_str
                    return FestivalInfo(**data)
                return None
            except Exception as e:
                logger.debug(f"Gemini festival check with model {model} failed: {e}")

        return None

    def get_festival_for_date(
        self,
        target_date: Optional[datetime.date] = None,
        use_ai_fallback: bool = True,
    ) -> Optional[FestivalInfo]:
        """
        Determines if the specified date (defaults to today) is a festival.
        First checks curated calendar, then queries Gemini AI if needed.
        """
        d = target_date or datetime.date.today()
        date_str = d.strftime("%Y-%m-%d")

        # 1. Curated Calendar Check
        if date_str in CURATED_FESTIVALS:
            f = CURATED_FESTIVALS[date_str]
            return FestivalInfo(
                is_festival=True,
                festival_name=f["name"],
                date_str=date_str,
                significance=f["significance"],
                motorcycle_theme=f["theme"],
                greeting_headline=f["headline"],
                blessing_message_hi=f["hi"],
                blessing_message_gu=f["gu"],
                blessing_message_en=f["en"],
                hook_angle=f.get("hook_angle", ""),
                share_cta=f.get("share_cta", ""),
                poll_question=f.get("poll_question", ""),
                mindset_tie_in=f.get("mindset_tie_in", ""),
            )

        # 2. Dynamic Gemini AI Fallback Check
        if use_ai_fallback:
            ai_fest = self.query_gemini_for_festival(date_str)
            if ai_fest and ai_fest.is_festival:
                return ai_fest

        return None

    def get_upcoming_festivals(
        self,
        days: int = 60,
        start_date: Optional[datetime.date] = None,
        use_ai_fallback: bool = False,
    ) -> List[FestivalInfo]:
        """Lists all festivals coming up in the next N days."""
        start = start_date or datetime.date.today()
        upcoming: List[FestivalInfo] = []
        for i in range(days):
            cur = start + datetime.timedelta(days=i)
            fest = self.get_festival_for_date(cur, use_ai_fallback=use_ai_fallback)
            if fest:
                upcoming.append(fest)
        return upcoming

    def is_upcoming_festival(
        self,
        days_ahead: int = 3,
        start_date: Optional[datetime.date] = None,
        use_ai_fallback: bool = False,
    ) -> List[Dict[str, Any]]:
        """
        Lead-time awareness helper: finds festivals occurring in 1..days_ahead days.
        Instagram 2025-2026 guidance recommends publishing festival Reels/Carousels
        2-3 days before the festival date for peak discovery and reshares.
        """
        start = start_date or datetime.date.today()
        window_days = max(1, int(days_ahead))
        results: List[Dict[str, Any]] = []
        for offset in range(1, window_days + 1):
            target = start + datetime.timedelta(days=offset)
            fest = self.get_festival_for_date(target, use_ai_fallback=use_ai_fallback)
            if fest and fest.is_festival:
                results.append(
                    {
                        "festival": fest,
                        "date_str": fest.date_str,
                        "days_until": offset,
                        "is_ideal_lead_window": offset in (2, 3),
                        "lead_time_note": (
                            f"Publish teaser/Reel now ({offset}d before {fest.festival_name})"
                            if offset in (2, 3)
                            else f"{fest.festival_name} is {offset} day(s) away"
                        ),
                    }
                )
        return results


def is_upcoming_festival(
    days_ahead: int = 3,
    start_date: Optional[datetime.date] = None,
) -> List[Dict[str, Any]]:
    """Module-level convenience wrapper for lead-time festival checks."""
    return FestivalDetector().is_upcoming_festival(
        days_ahead=days_ahead,
        start_date=start_date,
        use_ai_fallback=False,
    )
