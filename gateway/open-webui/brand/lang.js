/* Binary Star on the chat page: the language of Binary Star's own words. The image build loads it
   first, before the other brand scripts (gateway/compose.yaml), which ask it:

     bstarLang()              'en', 'hans' (Simplified: zh-CN and any other Chinese) or 'hant'
                              (Traditional: zh-TW, zh-HK, zh-MO)
     bstarT(en, hans, hant)   the words in that language; without hant, Traditional gets hans
     bstarWord(text)          a word the server sends in English (References' collections and
                              categories, the poses' groups), each part of "Full body · Kneeling"
                              on its own; a word not in WORDS stays as it is

   It follows Open WebUI's language (Settings > General > Language). Until Open WebUI has loaded it
   the page says lang="en" (index.html), so the choice is read where Open WebUI keeps it
   (localStorage "locale", else the browser's own), and the first frame is already right. A script
   that draws something once (a card, a button) draws it in the language of that moment; Open WebUI
   reloads its own words on a change, and ours follow at the next reload. */
(() => {
  function lang() {
    const set = document.documentElement.lang;
    let l = set && set !== 'en' ? set : null;
    try { l ||= localStorage.getItem('locale'); } catch (e) {}
    l = (l || navigator.language || '').toLowerCase();
    return l.startsWith('zh') ? (/(tw|hk|mo|hant)/.test(l) ? 'hant' : 'hans') : 'en';
  }
  window.bstarLang = lang;
  // [Simplified, Traditional], by the English in lower case
  const WORDS = {
    'video with sound': ['有声视频', '有聲影片'], 'image + motion video': ['图片 + 动作视频', '圖片 + 動作影片'],
    'video to video': ['视频转视频', '影片轉影片'], 'image to video': ['图片转视频', '圖片轉影片'],
    'text to video': ['文字转视频', '文字轉影片'], 'text or image (5b)': ['文字或图片 (5B)', '文字或圖片 (5B)'],
    // References' collections (references.py, index.json), and each one's kind
    'outfits': ['服装', '服裝'], 'anime outfits': ['动漫服装', '動漫服裝'], 'historical dress': ['历史服饰', '歷史服飾'],
    'portraits': ['人像', '人像'], 'hair & eyes': ['发型与眼睛', '髮型與眼睛'], 'expressions': ['表情', '表情'],
    'scenes': ['场景', '場景'], 'lighting': ['光线', '光線'], 'props': ['道具', '道具'], 'furniture': ['家具', '家具'],
    'poses': ['姿势', '姿勢'], 'outfit': ['服装', '服裝'], 'face': ['面孔', '臉孔'], 'hair': ['发型', '髮型'],
    'expression': ['表情', '表情'], 'scene': ['场景', '場景'], 'prop': ['道具', '道具'], 'pose': ['姿势', '姿勢'],
    // their categories
    'autumn': ['秋季', '秋季'], 'party': ['派对', '派對'], 'spring': ['春季', '春季'], 'summer': ['夏季', '夏季'],
    'winter': ['冬季', '冬季'], 'lingerie': ['内衣', '內衣'], 'sexy': ['性感', '性感'], 'swimsuit': ['泳装', '泳裝'],
    'swimwear': ['泳衣', '泳衣'], 'autumn & winter casual': ['秋冬休闲', '秋冬休閒'], 'commute & office': ['通勤与办公', '通勤與辦公'],
    'dresses & party': ['礼服与派对', '禮服與派對'], 'events & seasonal': ['活动与节日', '活動與節慶'], 'fantasy': ['奇幻', '奇幻'],
    'idol & stage': ['偶像与舞台', '偶像與舞台'], 'kimono': ['和服', '和服'], 'lolita & jirai': ['洛丽塔与地雷系', '蘿莉塔與地雷系'],
    'loungewear & pajamas': ['家居服与睡衣', '家居服與睡衣'], 'military & sci-fi': ['军装与科幻', '軍裝與科幻'],
    'occupations & cosplay': ['职业与角色扮演', '職業與角色扮演'], 'school uniforms': ['校服', '校服'], 'sports': ['运动', '運動'],
    'spring & summer casual': ['春夏休闲', '春夏休閒'], 'han dynasty': ['汉朝', '漢朝'], 'ming dynasty': ['明朝', '明朝'],
    'qing dynasty': ['清朝', '清朝'], 'republican era': ['民国', '民國'], 'shang dynasty': ['商朝', '商朝'], 'song dynasty': ['宋朝', '宋朝'],
    'tang dynasty': ['唐朝', '唐朝'], 'wedding': ['婚礼', '婚禮'], 'wei-jin period': ['魏晋', '魏晉'], 'yuan dynasty': ['元朝', '元朝'],
    'candid': ['抓拍', '抓拍'], 'front': ['正面', '正面'], 'bangs': ['刘海', '瀏海'], 'eye colour': ['眼睛颜色', '眼睛顏色'],
    'eye shape': ['眼型', '眼型'], 'hair accessories': ['发饰', '髮飾'], 'hair colour': ['发色', '髮色'], 'hairstyles': ['发型', '髮型'],
    'angry': ['生气', '生氣'], 'confused': ['困惑', '困惑'], 'disgusted': ['厌恶', '厭惡'], 'flirty': ['撩人', '撩人'],
    'happy': ['开心', '開心'], 'laughing': ['大笑', '大笑'], 'sad': ['难过', '難過'], 'scared': ['害怕', '害怕'], 'serious': ['严肃', '嚴肅'],
    'shy': ['害羞', '害羞'], 'silly': ['搞怪', '搞怪'], 'smug': ['得意', '得意'], 'surprised': ['惊讶', '驚訝'], 'tired': ['疲惫', '疲憊'],
    'city': ['城市', '城市'], 'history & fantasy': ['历史与奇幻', '歷史與奇幻'], 'indoors': ['室内', '室內'], 'nature': ['自然', '自然'],
    'studio': ['影棚', '攝影棚'], 'artistic': ['艺术', '藝術'], 'effects': ['特效', '特效'], 'portrait lighting': ['人像布光', '人像打光'],
    'spaces': ['空间', '空間'], 'time of day': ['时段', '時段'], 'everyday items': ['日常物品', '日常物品'], 'instruments': ['乐器', '樂器'],
    'traditional objects': ['传统器物', '傳統器物'], 'chinese style': ['中式', '中式'], 'seating': ['座椅', '座椅'],
    'studio sets': ['影棚布景', '攝影棚佈景'], 'tables': ['桌子', '桌子'],
    // the poses' parts (References' Poses, and the Pose picker's groups)
    'full body': ['全身', '全身'], 'upper body': ['上半身', '上半身'], 'kneeling': ['跪姿', '跪姿'], 'leaning back': ['后仰', '後仰'],
    'arched': ['拱背', '拱背'], 'leaning forward': ['前倾', '前傾'], 'lying down': ['躺姿', '躺姿'], 'side sit': ['侧坐', '側坐'],
    'w-sit': ['W 型坐', 'W 型坐'], 'sitting': ['坐姿', '坐姿'], 'squatting': ['蹲姿', '蹲姿'], 'standing': ['站姿', '站姿'],
    'twist': ['扭身', '扭身'], 'cute style': ['可爱风', '可愛風'], 'on all fours': ['四肢着地', '四肢著地'], 'special': ['特殊', '特殊'],
    'cleavage emphasis': ['强调乳沟', '強調乳溝'], 'daring': ['大胆', '大膽'], 'action': ['动作', '動作'], 'crouching': ['蹲伏', '蹲伏'],
    'lying': ['躺姿', '躺姿'],
  };
  window.bstarWord = text => {
    const l = lang();
    if (l === 'en' || !text) return text;
    return String(text).split(' · ').map(p => (WORDS[p.trim().toLowerCase()] || [p, p])[l === 'hant' ? 1 : 0]).join(' · ');
  };
  window.bstarT = (en, hans, hant) => {
    const l = lang();
    return l === 'en' || hans == null ? en : l === 'hant' && hant != null ? hant : hans;
  };
})();
