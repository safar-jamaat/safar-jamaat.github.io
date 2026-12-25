"""A name written in Bangla, in English letters, as such names stand on signs there: খুলনা is Khulna, বায়তুল আমান জামে মসজিদ is Baitul Aman Jame Masjid.
The words that come most are written by hand, the others letter by letter. It is the same name, only readable; nothing is translated or guessed."""
import re
BANGLA = re.compile('[\u0980-\u09ff]')
def one(s):
    """Three letters and two signs can be written in two ways. Here they are always one sign."""
    for a, b in (('\u09a1\u09bc', '\u09dc'), ('\u09a2\u09bc', '\u09dd'), ('\u09af\u09bc', '\u09df'), ('\u09c7\u09be', '\u09cb'), ('\u09c7\u09d7', '\u09cc'), ('\u0964', ' '), ('\u200c', ''), ('\u200d', '')): s = s.replace(a, b)
    return s
WORDS = {one(k): v for k, v in (w.split('=') for w in """
মসজিদ=Masjid মাসজিদ=Masjid মসজিদে=Masjid-e জামে=Jame জামেয়া=Jamia জামিয়া=Jamia জামিআ=Jamia জামি=Jami জুমা=Juma বায়তুল=Baitul বাইতুল=Baitul বায়তুস=Baitus বাইতুস=Baitus বায়তুর=Baitur বাইতুর=Baitur বায়তুন=Baitun বাইতুন=Baitun বায়তুশ=Baitush বাইতুশ=Baitush
আল=Al আল্লাহ=Allah আল্লাহর=Allahr আমান=Aman আমিন=Amin আমীন=Amin নূর=Noor নুর=Noor নূরানী=Noorani নুরানী=Noorani ফালাহ=Falah মামুর=Mamur মা'মুর=Mamur মোকাররম=Mukarram মুকাররম=Mukarram মোকাররাম=Mukarram সালাম=Salam রহমান=Rahman রহমত=Rahmat জান্নাত=Jannat জান্নাহ=Jannah ফেরদৌস=Firdaus ফিরদাউস=Firdaus
কেন্দ্রীয়=Kendriya কেন্দ্রিয়=Kendriya আলিয়া=Alia হজ্জ=Hajj হজ্ব=Hajj জাতীয়=Jatiya মডেল=Model বড়=Bara ছোট=Chhota পুরাতন=Puratan পুরান=Puran নতুন=Natun নয়া=Naya শাহী=Shahi উত্তর=Uttar দক্ষিণ=Dakshin পূর্ব=Purba পশ্চিম=Pashchim মধ্য=Madhya মধ্যপাড়া=Madhyapara উত্তরপাড়া=Uttarpara দক্ষিণপাড়া=Dakshinpara পূর্বপাড়া=Purbapara পশ্চিমপাড়া=Pashchimpara
রোড=Road সড়ক=Sarak লেন=Lane স্টেশন=Station কলেজ=College স্কুল=School হাইস্কূল=High-School থানা=Thana উপজেলা=Upazila জেলা=Zila সদর=Sadar বাজার=Bazar হাট=Hat ঘাট=Ghat বাড়ি=Bari বাড়ী=Bari পাড়া=Para গ্রাম=Gram মোড়=Mor কলোনি=Colony কলোনী=Colony আবাসিক=Abashik এলাকা=Elaka হাউজিং=Housing সেক্টর=Sector ব্লক=Block ওয়াকফ=Waqf
মাদ্রাসা=Madrasa মাদরাসা=Madrasa মাদ্রাসাহ=Madrasa দারুল=Darul দারুস=Darus উলূম=Uloom উলুম=Uloom কুরআন=Quran কোরআন=Quran হাফিজিয়া=Hafizia হাফেজিয়া=Hafizia এতিমখানা=Etimkhana মারকাজ=Markaz মারকায=Markaz মারকাজুল=Markazul ইসলাম=Islam ইসলামিক=Islamic ইসলামিয়া=Islamia ইসলামী=Islami আহলে=Ahle হাদীস=Hadith হাদিস=Hadith সুন্নাহ=Sunnah সুন্নিয়া=Sunnia
হাজী=Haji হাজি=Haji মোল্লা=Molla মোল্লাবাড়ী=Mollabari মৌলভী=Maulvi মাওলানা=Maulana মিয়া=Miah খান=Khan চৌধুরী=Chowdhury সরকার=Sarkar শেখ=Sheikh সৈয়দ=Syed মোহাম্মদ=Mohammad মুহাম্মদ=Muhammad মোহাম্মদী=Mohammadi মুহাম্মাদ=Muhammad আবু=Abu বকর=Bakr উমর=Umar ওমর=Omar ওসমান=Osman উসমান=Usman আলী=Ali বেলাল=Belal বিলাল=Bilal হযরত=Hazrat শাহ=Shah রাঃ=RA রা=RA
ঢাকা=Dhaka চট্টগ্রাম=Chattogram সিলেট=Sylhet খুলনা=Khulna রাজশাহী=Rajshahi রংপুর=Rangpur বরিশাল=Barishal ময়মনসিংহ=Mymensingh কুমিল্লা=Cumilla নোয়াখালী=Noakhali ফেনী=Feni কক্সবাজার=Cox's-Bazar টাঙ্গাইল=Tangail গাজীপুর=Gazipur নারায়ণগঞ্জ=Narayanganj যশোর=Jashore বগুড়া=Bogura পাবনা=Pabna দিনাজপুর=Dinajpur ব্রাহ্মণবাড়িয়া=Brahmanbaria
আজিজ=Aziz আজম=Azam রাজ্জাক=Razzak মুন্সি=Munshi মুন্সী=Munshi ক্বারী=Qari কারী=Qari সেন্টার=Centre রিসার্চ=Research ক্যাম্প=Camp ক্যান্টনমেন্ট=Cantonment মাস্টার=Master নিউ=New এয়ারপোর্ট=Airport আয়েশা=Ayesha উদ্দিন=Uddin উদ্দীন=Uddin জুম্মা=Jumma জিয়া=Zia তাকওয়া=Taqwa তাক্বওয়া=Taqwa মদিনা=Madina মদীনা=Madina মক্কা=Makkah কাবা=Kaaba কুবা=Quba আকসা=Aqsa নামাজ=Namaz মুসলিম=Muslim হোসেন=Hossain হাসান=Hasan মৌলভীবাজার=Moulvibazar কুয়াকাটা=Kuakata লক্ষ্মীপুর=Lakshmipur
নদী=Nadi খাল=Khal বিল=Bil মহাসড়ক=Mahasarak সেতু=Setu ব্রিজ=Bridge নং=No. ও=o এর=er
""".split())}
SOUND = dict(zip('কখগঘঙচছজঝঞটঠডঢণতথদধনপফবভমযরলশষসহ', 'k kh g gh ng ch chh j jh n t th d dh n t th d dh n p f b bh m j r l sh sh s h'.split())) | {'\u09dc': 'r', '\u09dd': 'rh', '\u09df': 'y', 'ৎ': 't'}
ALONE = dict(zip('অআইঈউঊঋএঐওঔ', 'a a i i u u ri e oi o ou'.split())); SIGN = dict(zip('ািীুূৃেৈোৌ', 'a i i u u ri e oi o ou'.split())); FIGURE = dict(zip('০১২৩৪৫৬৭৮৯', '0123456789'))
ENDS = [(one(k), v) for k, v in (('গঞ্জ', 'ganj'), ('পুর', 'pur'), ('নগর', 'nagar'), ('পাড়া', 'para'), ('বাজার', 'bazar'), ('হাট', 'hat'), ('গ্রাম', 'gram'), ('বাড়ি', 'bari'), ('বাড়ী', 'bari'), ('গাছা', 'gachha'), ('গাঁও', 'gaon'), ('খালী', 'khali'), ('খালি', 'khali'))]
def word(w):
    for k, v in ENDS:
        if w.endswith(k) and len(w) > len(k) + 1 and w[-len(k) - 1] != '্': a = w[:-len(k)]; return (WORDS.get(a) or sounds(a)) + v
    if w.startswith('চর') and len(w) > 4 and w[2] in SOUND: return 'Char' + sounds(w[2:]).lower()
    return sounds(w)
def sounds(w):
    """Letter by letter. The a that no letter shows is not spoken at the end of a word, nor between a syllable and the next."""
    l = []; i = 0      # [sound, vowel]: vowel None where none is written, '' where it is forbidden
    while i < len(w):
        c = w[i]; i += 1
        if c in SOUND:
            v = None
            if i < len(w) and w[i] in SIGN: v = SIGN[w[i]]; i += 1
            elif i < len(w) and w[i] == '্': v = ''; i += 1
            after = l and l[-1][1] == ''; l.append(['y' if c == 'য' and after else 'w' if c == 'ব' and after and l[-1][0] in ('k', 's', 'sh', 't', 'd', 'j') else SOUND[c], v])
        elif c in ALONE: l.append(['', ALONE[c]])
        elif c == 'ং': l.append(['ng', ''])
        elif c in FIGURE: l.append([FIGURE[c], ''])
        elif c == 'ঁ': l.append(['n', ''])
        elif c in 'ঃ\u09bc': pass
        else: l.append([c, ''])
    for k, (s, v) in enumerate(l):
        if v is not None: continue
        last = k == len(l) - 1; before = k and l[k - 1][1] != ''; follows = not last and l[k + 1][0] and l[k + 1][1] not in (None, '')
        l[k][1] = '' if last and k or before and follows else 'a'
    s = ''.join(a + b for a, b in l); s = re.sub('oya', 'wa', s) if s.startswith('oya') else re.sub('(?<=[aeiou])oya', 'wa', s); s = re.sub('iya', 'ia', s); s = re.sub('(.)y(?=[^aeiou]|$)', lambda m: m[1] + ('i' if m[1] in 'aou' else ''), s); s = re.sub('chchh', 'cch', s); return s[:1].upper() + s[1:]
def latin(s):
    """The whole name; what is written in English letters already stays."""
    s = one(s)
    return re.sub(r"[\u0980-\u09ff']+", lambda m: WORDS.get(m[0].strip("'")) or word(m[0]), s).replace('  ', ' ').strip()
if __name__ == '__main__':
    import sys
    for l in sys.stdin: print(latin(l.rstrip('\n')))
