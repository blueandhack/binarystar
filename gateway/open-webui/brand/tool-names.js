/* Binary Star on the chat page: tools by readable names. Open WebUI shows a tool call by the name the
   model called it: "View Result from binarystar-assistant_mail_search", "Allow binarystar-assistant_
   draft_reply?". This puts the words a person would use in its place ("View Result from mail search",
   "Allow reply draft?"), in Binary Star's language (lang.js). Hovering over the row still shows the
   real name (Open WebUI's own title), for whoever looks into what the model did.

   It changes only words on the screen, never what is saved, sent or asked, so an Open WebUI upgrade
   can at worst bring the raw names back; it can't break a chat. Where it looks:

     a tool call's row (a [role=button] that opens and closes), its approval row (beside Allow and
     Deny), and the line over a tool's embed (a map)   every snake_case name, and the one-word
                                                       tool names in TOOLS
     anywhere else in a chat, outside code and the     only the Assistant's and the lab's prefixed
     message box                                       names (binarystar-assistant_..., binarystar_...),
                                                       which are never ordinary words

   A name not in TOOLS still reads: binarystar-assistant_flight_status becomes "flight status". Add a
   new tool here when its words should be better than its name. */
(() => {
  // name: [English, Simplified Chinese, Traditional Chinese (optional: Simplified otherwise)]
  const TOOLS = {
    // The Assistant (gateway/assistant/tools.py)
    mail_unread: ['Unread mail', '未读邮件', '未讀郵件'], mail_search: ['Mail search', '搜索邮件', '搜尋郵件'],
    mail_read: ['Read mail', '读邮件', '讀郵件'], mail_attachment: ['Mail attachment', '邮件附件', '郵件附件'],
    draft_reply: ['Reply draft', '回复草稿', '回覆草稿'], draft_mail: ['Mail draft', '邮件草稿', '郵件草稿'],
    send_push: ['Phone notification', '手机通知', '手機通知'], watcher_status: ['Watcher status', '守望状态', '守望狀態'],
    watcher_pause: ['Pause the watcher', '暂停守望', '暫停守望'], watcher_resume: ['Resume the watcher', '恢复守望', '恢復守望'],
    watcher_check_now: ['Mail check now', '立即查看邮件', '立即查看郵件'], watcher_settings: ['Watcher settings', '守望设置', '守望設定'],
    watcher_rules: ['Watcher rules', '守望规则', '守望規則'], watcher_held: ['Held mail', '暂存的邮件', '暫存的郵件'],
    remind_me: ['Reminder', '提醒', '提醒'], follow_up: ['Follow-up', '跟进', '跟進'],
    reminder_cancel: ['Cancel a reminder', '取消提醒', '取消提醒'], reminders: ['Reminders', '提醒列表', '提醒列表'],
    calendar_events: ['Calendar', '日历', '行事曆'], calendar_free: ['Free time', '空闲时间', '空閒時間'],
    calendar_add: ['New event', '新建日程', '新增行程'], calendar_change: ['Change an event', '修改日程', '修改行程'],
    calendar_delete: ['Delete an event', '删除日程', '刪除行程'], calendar_invitations: ['Invitations', '邀请', '邀請'],
    calendar_respond: ['Answer an invitation', '回复邀请', '回覆邀請'], mail_dates: ['Dates from mail', '邮件里的日期', '郵件裡的日期'],
    mail_date_dismiss: ['Dismiss a date', '忽略日期', '忽略日期'], mail_waiting: ['Mail waiting on me', '待我回复的邮件', '待我回覆的郵件'],
    drive_search: ['Drive search', '搜索云端硬盘', '搜尋雲端硬碟'], drive_read: ['Read a Drive file', '读云端文件', '讀雲端檔案'],
    weather: ['Weather', '天气', '天氣'], weather_home: ['Home for the weather', '天气的家', '天氣的家'],
    trips: ['Trips', '行程', '行程'], drive_time: ['Drive time', '车程', '車程'], show_map: ['Map', '地图', '地圖'],
    money_ahead: ['Money ahead', '即将到来的支出', '即將到來的支出'], subscriptions: ['Subscriptions', '订阅', '訂閱'],
    bank_balances: ['Bank balances', '银行余额', '銀行餘額'], bank_spending: ['Spending', '支出', '支出'],
    bank_transactions: ['Transactions', '交易记录', '交易紀錄'], bank_recurring: ['Repeating charges', '定期扣款', '定期扣款'],
    money_dismiss: ['Dismiss a payment', '忽略付款', '忽略付款'], person: ['Person', '联系人', '聯絡人'],
    waiting_on_others: ['Waiting on others', '等别人回复', '等別人回覆'], packages: ['Packages', '包裹', '包裹'],
    package_dismiss: ['Dismiss a package', '忽略包裹', '忽略包裹'], cases: ['Cases', '事项', '事項'],
    case_read: ['Case timeline', '事项时间线', '事項時間線'], case_suggest: ['Cases to follow', '可跟进的事项', '可跟進的事項'],
    case_track: ['Follow a case', '跟进事项', '跟進事項'], case_note: ['Case note', '事项备注', '事項備註'],
    case_close: ['Close a case', '结束事项', '結束事項'], returns: ['Return windows', '退货期限', '退貨期限'],
    warranties: ['Warranties', '保修', '保固'], purchase_dismiss: ['Dismiss a purchase', '忽略购买', '忽略購買'],
    letter_file: ['File a letter', '归档信件', '歸檔信件'], letters: ['Letters', '信件', '信件'],
    price_check: ['Price check', '查价格', '查價格'], price_watch: ['Watch a price', '盯价格', '盯價格'],
    price_watches: ['Watched prices', '盯着的价格', '盯著的價格'], price_unwatch: ['Stop watching a price', '不再盯价格', '不再盯價格'],
    meeting_prep: ['Meeting prep', '会前准备', '會前準備'], meeting_recap: ['Meeting recap', '会议回顾', '會議回顧'],
    meeting_save: ['Save a recap', '保存回顾', '儲存回顧'], meeting_recaps: ['Meeting recaps', '会议回顾列表', '會議回顧列表'],
    meeting_action_done: ['Action item done', '完成待办', '完成待辦'],
    flights: ['Flights', '航班', '航班'], flight_dismiss: ['Dismiss a flight', '忽略航班', '忽略航班'],
    week_plan: ['Your week', '本周安排', '本週安排'], plan_add: ['Plan time blocks', '安排时间块', '安排時間塊'],
    plan_clear: ['Clear planned blocks', '清除已安排的时间块', '清除已安排的時間塊'],
    // The lab (gateway's binarystar MCP)
    lab_status: ['Lab status', '实验室状态', '實驗室狀態'], list_models: ['Models', '模型列表', '模型列表'],
    // Open WebUI's own, and the ones Binary Star adds to it
    search_web: ['Web search', '网页搜索', '網頁搜尋'], fetch_url: ['Read a page', '读网页', '讀網頁'],
    screenshot_page: ['Page screenshot', '网页截图', '網頁截圖'], generate_image: ['Picture', '图片', '圖片'],
    generate_video: ['Video', '视频', '影片'], generate_music: ['Song', '歌曲', '歌曲'], execute_code: ['Code', '代码', '程式碼'],
    get_current_timestamp: ['The time', '当前时间', '目前時間'], search_memories: ['Memory search', '搜索记忆', '搜尋記憶'],
    recall_memories: ['Memories', '回忆', '回憶'], update_memory: ['Remember', '记住', '記住'], list_memories: ['Memories', '记忆', '記憶'],
    search_notes: ['Note search', '搜索笔记', '搜尋筆記'], view_note: ['Note', '笔记', '筆記'], manage_note: ['Note', '笔记', '筆記'],
    search_chats: ['Chat search', '搜索对话', '搜尋對話'], view_chat: ['A past chat', '以前的对话', '以前的對話'],
    query_knowledge_bases: ['Knowledge', '知识库', '知識庫'], search_knowledge_bases: ['Knowledge search', '搜索知识库', '搜尋知識庫'],
    query_knowledge_files: ['Knowledge', '知识库', '知識庫'], search_knowledge_files: ['Knowledge search', '搜索知识库', '搜尋知識庫'],
    write_todos: ['To-dos', '待办', '待辦'], delegate_task: ['A helper', '助手', '助手'], manage_automation: ['Automation', '自动化', '自動化'],
    list_automations: ['Automations', '自动化', '自動化'], search_calendar_events: ['Calendar search', '搜索日历', '搜尋行事曆'],
    manage_calendar_event: ['Calendar event', '日程', '行程'], display_file: ['File', '文件', '檔案'], view_file: ['File', '文件', '檔案'],
    view_skill: ['Skill', '技能', '技能'], list_available_skills: ['Skills', '技能', '技能'], ask_user: ['Question', '提问', '提問'],
    send_message: ['Message', '消息', '訊息'], timer: ['Timer', '计时器', '計時器'], manage_model: ['Model', '模型', '模型'],
    manage_tool: ['Tool', '工具', '工具'], create_tool: ['New tool', '新工具', '新工具'],
    // Open Terminal
    run_command: ['Command', '命令', '命令'], bash: ['Command', '命令', '命令'], read_file: ['Read a file', '读文件', '讀檔案'],
    write_file: ['Write a file', '写文件', '寫檔案'], write: ['Write a file', '写文件', '寫檔案'],
    replace_file_content: ['Edit a file', '改文件', '改檔案'], grep_search: ['Search files', '搜索文件', '搜尋檔案'],
    list_files: ['Files', '文件列表', '檔案列表'], get_process_status: ['Process', '进程', '行程序'],
    send_process_input: ['Process input', '进程输入', '行程序輸入'], kill_process: ['Stop a process', '停止进程', '停止行程序'],
    list_processes: ['Processes', '进程列表', '行程序列表'], manage_browser: ['Browser', '浏览器', '瀏覽器'],
    browser_tabs: ['Browser tabs', '浏览器标签', '瀏覽器分頁'], desktop_action: ['Desktop', '桌面', '桌面'],
    desktop_screenshot: ['Desktop screenshot', '桌面截图', '桌面截圖'],
  };
  const say = (t) => (window.bstarT ? bstarT(t[0], t[1], t[2]) : t[0]);
  const SINGLE = Object.keys(TOOLS).filter((k) => !k.includes('_'));
  const PREFIXED = /\b(?:binarystar-assistant|binarystar)_[a-z0-9_]+/g;
  const ANY = new RegExp('\\b(?:binarystar-assistant_|binarystar_)?(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|' + SINGLE.join('|') + ')\\b', 'g');

  function words(raw, mid) {
    const name = raw.replace(/^binarystar(?:-assistant)?_/, '');
    const t = TOOLS[name];
    let w = t ? say(t) : name.replace(/_/g, ' ');
    // inside a sentence ("View Result from …", "Allow …?") an English word starts small
    if (mid && /^[A-Z][a-z]/.test(w) && !/^(Drive|Open)\b/.test(w)) w = w[0].toLowerCase() + w.slice(1);
    else if (!mid) w = w[0].toUpperCase() + w.slice(1);
    return w;
  }

  function toolRow(el) {
    return el.closest('[role="button"][aria-expanded]')
      || (el.parentElement && el.parentElement.querySelector(':scope > span > .tool-call-allow-button, :scope > .tool-call-allow-button'))
      || (el.nextElementSibling && /tool-call-embed/.test(el.nextElementSibling.id || ''));
  }

  function fix(node) {
    const text = node.nodeValue;
    if (!text || text.indexOf('_') < 0 && !SINGLE.some((s) => text.includes(s))) return;
    const el = node.parentElement;
    if (!el || el.closest('pre, code, textarea, input, [contenteditable="true"], script, style')) return;
    const re = toolRow(el) ? ANY : PREFIXED;
    re.lastIndex = 0;
    if (!re.test(text)) return;
    re.lastIndex = 0;
    const out = text.replace(re, (m, at) => words(m, at > 0 && /\S/.test(text.slice(0, at))));
    if (out !== text) node.nodeValue = out;
  }

  function scan(root) {
    if (root.nodeType === 3) return fix(root);
    if (root.nodeType !== 1) return;
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) fix(n);
  }

  function start() {
    scan(document.body);
    new MutationObserver((list) => {
      for (const m of list) {
        if (m.type === 'characterData') fix(m.target);
        else m.addedNodes.forEach(scan);
      }
    }).observe(document.body, { childList: true, subtree: true, characterData: true });
  }
  document.body ? start() : document.addEventListener('DOMContentLoaded', start);
})();
