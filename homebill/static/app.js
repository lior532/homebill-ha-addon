'use strict';
(() => {
  const $ = id => document.getElementById(id);
  const money = cents => new Intl.NumberFormat('he-IL', {style:'currency',currency:'ILS'}).format(cents / 100);
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  let boot = null, detail = null, selected = null, settings = false, showSettlement = false, busy = false, pending = null, profilePending = null, calendar = null;
  let directory = new Map();
  const name = id => directory.get(id)?.name || 'משתתף';
  const currentMonth = () => $('month').value;
  const today = () => {
    const parts = new Intl.DateTimeFormat('en-CA',{timeZone:boot?.timezone || 'Asia/Jerusalem',year:'numeric',month:'2-digit',day:'2-digit'}).formatToParts(new Date());
    const field = type => parts.find(p=>p.type===type).value;
    return field('year')+'-'+field('month')+'-'+field('day');
  };
  const displayDate = date => date.split('-').reverse().join('.');
  const balanceText = cents => cents > 0 ? 'לקבל '+money(cents) : cents < 0 ? 'להחזיר '+money(-cents) : 'מאוזן';
  const canEdit = () => detail?.group.is_member && !detail.status.closed;
  const notice = (message, error=false) => { $('notice').textContent=message; $('notice').className=error?'error':'sub'; };

  async function api(path, options={}) {
    const response = await fetch(path, {cache:'no-store',credentials:'same-origin',...options});
    let body;
    try { body=await response.json(); } catch { throw Object.assign(new Error('התקבלה תשובה לא תקינה מהשרת'), {status:response.ok?0:response.status}); }
    if(!response.ok) throw Object.assign(new Error(body.error || 'הבקשה נכשלה'), {status:response.status});
    return body;
  }
  async function load(groupId=detail?.group.id, targetMonth=currentMonth()) {
    boot=await api('api/bootstrap');
    directory=new Map(boot.users.map(u=>[u.id,u]));
    $('identity').textContent='מחובר/ת: '+boot.user.name+(boot.development?' · פיתוח מקומי':'');
    $('version').textContent=boot.version;
    $('month').value=targetMonth || today().slice(0,7);
    $('month-display').textContent = new Intl.DateTimeFormat('he-IL', {
      month: 'long', year: 'numeric', timeZone: 'UTC'
    }).format(new Date(currentMonth() + '-01T00:00:00Z'));
    const available=boot.groups.find(g=>g.id===groupId) || boot.groups[0];
    $('empty').hidden=!!available; $('workspace').hidden=!available;
    $('group').innerHTML=boot.groups.map(g=>'<option value="'+g.id+'">'+esc(g.name)+'</option>').join('');
    if(!available){detail=null;settings=false;$('settings-button').hidden=true;$('settings-button').setAttribute('aria-expanded','false');return;}
    $('group').value=available.id;
    detail=await api('api/groups/'+available.id+'?month='+encodeURIComponent(currentMonth()));
    for(const u of detail.users)directory.set(u.id,u);
    if(!detail.totals.people.includes(selected)) selected=detail.group.members.includes(boot.user.id)?boot.user.id:detail.totals.people[0];
    render();
  }
  async function refresh() {
    if(busy)return;
    await runLoading(async()=>{await load();notice('הנתונים עודכנו.');});
  }
  async function runLoading(fn) {
    const controls=[...document.querySelectorAll('button,input,select')].map(el=>[el,el.disabled]);
    busy=true; for(const [el] of controls)el.disabled=true;
    try { await fn(); }
    catch(error){notice(error.message || 'אין חיבור לשרת',true);}
    finally { busy=false; for(const [el,disabled] of controls)if(el.isConnected)el.disabled=disabled; if(detail)applyPermissions(); }
  }
  function applyPermissions() {
    $('add').disabled=!canEdit();
    $('settings-button').hidden=!detail.group.is_admin;
    $('close-button').hidden=!detail.group.is_admin;
  }
  async function execute(action, data, isNew=false) {
    if(busy)return;
    if(pending){$('dialog-error').textContent='קיימת פעולה שעדיין לא אושרה. יש לבצע ניסיון חוזר לפני פעולה נוספת.';return;}
    const body={request_id:crypto.randomUUID(),action,data};
    if(!isNew)Object.assign(body,{group_id:detail.group.id,revision:detail.group.revision});
    pending=body;
    await submitPending();
  }
  async function submitPending() {
    if(busy||!pending)return;
    const body=pending;
    await runLoading(async()=>{
      let result;
      try {
        result=await api('api/command',{method:'POST',headers:{'Content-Type':'application/json','X-HomeBill':'1'},body:JSON.stringify(body)});
      }catch(error){
        if(error.status && error.status<500){pending=null;$('retry-box').hidden=true;}
        else $('retry-box').hidden=false;
        $('dialog-error').textContent=error.message || 'אין חיבור לשרת. אפשר לנסות שוב בלי ליצור רישום כפול.';
        if(error.status===409){$('dialog').close();await load();}
        throw error;
      }
      pending=null;$('retry-box').hidden=true;$('dialog').close();calendar=null;
      try { await load(result.group_id); notice(''); }
      catch { notice('הפעולה נשמרה, אך רענון הנתונים נכשל. לחצו על רענון לפני פעולה נוספת.',true); }
    });
  }
  function render() {
    const g=detail.group,t=detail.totals,b=t.balances[selected];
    $('status').textContent=detail.status.closed?'חודש סגור':'חודש פתוח';
    $('readonly').hidden=g.is_member;
    $('people').innerHTML=t.people.map(p=>'<button type="button" class="person" data-person="'+p+'" aria-pressed="'+(p===selected)+'">'+esc(name(p))+(p===g.admin_id?' · מנהל/ת':'')+(!g.members.includes(p)?' · היסטוריה':'')+'</button>').join('');
    $('status').classList.toggle('closed', detail.status.closed);
    $('total-value').textContent = money(t.total);
    $('share-value').textContent = money(t.shares[selected]);
    $('balance-label').textContent = b < 0 ? 'יתרת חוב' : b > 0 ? 'יתרת זיכוי' : 'יתרה מאוזנת';
    $('balance-value').classList.toggle('debt', b < 0);
    $('balance-value').textContent = money(Math.abs(b));
    $('paid-summary').textContent = 'שילם/ה החודש: ' + money(t.paid[selected]);
    $('table-title').textContent='ההוצאות של '+name(selected);
    const rows=detail.expenses.filter(e=>e.payer_id===selected);
    $('rows').innerHTML = rows.map(expense => {
      const parts = Object.values(expense.parts);
      const splitLabel = new Set(parts).size === 1
        ? money(parts[0]) + ' לאדם'
        : 'לפרטי החלוקה';
      return '<tr class="expense-row">' +
        '<td><button class="link" type="button" data-expense="' + expense.id + '">' + esc(expense.name) + '</button></td>' +
        '<td class="num">' + displayDate(expense.date) + '<span class="mobile-detail"> · ' + parts.length + ' משתתפים</span></td>' +
        '<td class="num">' + money(expense.amount) + '<small class="mobile-detail">' + splitLabel + '</small></td></tr>';
    }).join('') || '<tr><td colspan="3" class="empty">אין הוצאות למשתתף הזה בחודש הנבחר</td></tr>';
    $('table-total').innerHTML='<tr><td colspan="2">סה״כ בטבלה</td><td class="num">'+money(t.paid[selected])+'</td></tr>';
    $('close-button').textContent=detail.status.closed?'פתיחת חודש מחדש':'סגירת חודש';
    $('settings-button').setAttribute('aria-expanded',String(settings&&g.is_admin));
    renderSettings();renderSettlement();applyPermissions();
  }
  function renderSettings() {
    $('settings').hidden=!settings||!detail.group.is_admin;
    if($('settings').hidden)return;
    const g=detail.group,available=boot.users.filter(u=>!u.guest&&!g.members.includes(u.id));
    $('settings').innerHTML='<div class="row between"><h2>הגדרות קבוצה</h2><button type="button" data-hide-settings="yes">סגירה</button></div><form id="group-settings" class="form"><label>שם הקבוצה<input name="name" required maxlength="60" value="'+esc(g.name)+'"></label><label class="check"><input type="checkbox" name="private" '+(g.private?'checked':'')+'> הסתר ממי שאינו חבר בקבוצה</label><div class="full"><button class="primary" type="submit">שמירת הגדרות</button></div></form><section class="section"><h3>ניהול משתתפים</h3><div>'+g.members.map(p=>'<div class="member-row"><span>'+esc(name(p))+(p===g.admin_id?' · מנהל/ת':'')+(directory.get(p)?.guest?' · ללא חשבון':'')+'</span><button type="button" data-remove="'+p+'" '+(p===g.admin_id?'disabled':'')+'>הסרה מהקבוצה</button></div>').join('')+'</div><p class="sub">הוספה והסרה משפיעות על הוצאות חדשות בלבד. הוצאות וחובות קיימים נשמרים.</p>'+(available.length?'<form id="member-add" class="row"><label>משתמש קיים<select name="user_id">'+available.map(u=>'<option value="'+u.id+'">'+esc(u.name)+(u.guest?' · ללא חשבון':'')+'</option>').join('')+'</select></label><button type="submit">הוספה לקבוצה</button></form>':'<p class="sub">אין משתמשים נוספים ברשימה. בעלי חשבון Home Assistant יופיעו אחרי שיפתחו את HomeBill פעם אחת; לאחר מכן לחצו על רענון.</p>')+'<form id="guest-add" class="row"><label>שם האורח<input name="name" required maxlength="60" placeholder="שם המשתתף"></label><button type="submit">הוספת אורח</button></form><p class="sub">משתתף ללא חשבון נכלל בהתחשבנות, ללא אפשרות כניסה אישית. אין כאן יצירה או מחיקה של חשבונות Home Assistant.</p></section><div><button type="button" id="audit-button">היסטוריית שינויים</button></div>';
  }
  function renderSettlement() {
    $('settle-button').setAttribute('aria-expanded',String(showSettlement));
    $('settlement-body').hidden=!showSettlement;
    if(!showSettlement)return;
    const t=detail.totals;
    $('settlement-content').innerHTML='<h2>התחשבנות · '+esc(detail.group.name)+'</h2><p class="sub">'+(detail.status.closed?'ההוצאות נעולות. אפשר להמשיך לתעד החזרים.':'חישוב זמני: שינוי הוצאות ישנה את היתרות.')+'</p><div>'+t.people.map(p=>'<p>'+esc(name(p))+' · '+balanceText(t.balances[p])+'</p>').join('')+'</div><h3>העברות שנותרו</h3>'+(t.transfers.length?t.transfers.map((p,i)=>'<div class="transfer"><span>'+esc(name(p.from_id))+' צריך/ה להעביר ל'+esc(name(p.to_id))+' <strong class="num">'+money(p.amount)+'</strong></span>'+(detail.group.is_member?'<button type="button" data-payment="'+i+'">תיעוד החזר</button>':'')+'</div>').join(''):'<p class="good">כל היתרות מאוזנות</p>')+'<h3>החזרים שתועדו</h3>'+(detail.payments.length?detail.payments.map(p=>'<p class="sub">'+esc(name(p.from_id))+' אל '+esc(name(p.to_id))+' · '+money(p.amount)+' · '+displayDate(p.date)+' · תועד על ידי '+esc(name(p.creator_id))+'</p>').join(''):'<p class="sub">עדיין לא תועדו החזרים לחודש הזה</p>');
  }
  function modal(title, content) {
    calendar=null;$('dialog-title').textContent=title;$('dialog-content').innerHTML=content;$('dialog-error').textContent='';
    if(!$('dialog').open)$('dialog').showModal();
  }
  function dateField(value,disabled=false) {
    return '<div class="date-field"><span>תאריך</span><input id="chosen-date" name="date" type="hidden" value="'+value+'"><button id="date-button" class="date-button" type="button" data-calendar="yes" aria-expanded="false" aria-controls="calendar" '+(disabled?'disabled':'')+'><span>'+displayDate(value)+'</span><span aria-hidden="true">▦</span></button><div id="calendar" class="calendar" hidden></div></div>';
  }
  function renderCalendar() {
    if(!calendar)return;
    const [year,month]=calendar.split('-').map(Number),first=new Date(Date.UTC(year,month-1,1)),count=new Date(Date.UTC(year,month,0)).getUTCDate();
    const caption=new Intl.DateTimeFormat('he-IL',{month:'long',year:'numeric',timeZone:'UTC'}).format(first);
    $('calendar').hidden=false; $('date-button').setAttribute('aria-expanded','true');
    $('calendar').innerHTML='<div class="row between"><button type="button" data-cal-step="-1" aria-label="חודש קודם">→</button><strong>'+caption+'</strong><button type="button" data-cal-step="1" aria-label="חודש הבא">←</button></div><div class="days">'+['א׳','ב׳','ג׳','ד׳','ה׳','ו׳','ש׳'].map(d=>'<span class="weekday">'+d+'</span>').join('')+Array.from({length:first.getUTCDay()},()=>'<span></span>').join('')+Array.from({length:count},(_,i)=>{const d=calendar+'-'+String(i+1).padStart(2,'0');return '<button class="day" type="button" data-day="'+d+'" aria-label="'+displayDate(d)+(d===today()?' · היום':'')+'" '+(d===today()?'aria-current="date"':'')+' aria-pressed="'+(d===$('chosen-date').value)+'">'+(i+1)+'</button>';}).join('')+'</div><div class="row between"><button type="button" class="link" data-today="yes">היום</button><button type="button" class="link" data-hide-calendar="yes">סגירה</button></div><p class="sub">מסגרת: היום · רקע: התאריך הנבחר</p>';
  }
  function expenseDialog(id) {
    const e=detail.expenses.find(row=>row.id===id),write=canEdit();
    const payers=[...new Set([...detail.group.members,...(e?[e.payer_id]:[])])];
    const payer=e?.payer_id || (payers.includes(selected)?selected:boot.user.id);
    const date=e?.date || (today().startsWith(currentMonth())?today():currentMonth()+'-01');
    modal(e?'פרטי הוצאה':'הוספת הוצאה','<form id="expense-form" class="form" data-id="'+(e?.id||'')+'"><label>שם ההוצאה<input name="name" required maxlength="120" value="'+esc(e?.name||'')+'" '+(!write?'disabled':'')+'></label>'+dateField(date,!write)+'<label>סכום כולל בשקלים<input name="amount" type="number" inputmode="decimal" min="0.01" max="1000000" step="0.01" value="'+(e?(e.amount/100).toFixed(2):'')+'" required '+(!write?'disabled':'')+'></label><label>מי שילם<select name="payer_id" '+(!write?'disabled':'')+'>'+payers.map(p=>'<option value="'+p+'" '+(p===payer?'selected':'')+'>'+esc(name(p))+'</option>').join('')+'</select></label>'+receiptFields(e,write)+'<p class="sub full">'+(e?'הוזן על ידי '+esc(name(e.creator_id))+' · '+new Date(e.created_at).toLocaleString('he-IL',{timeZone:boot.timezone})+'<br>עודכן על ידי '+esc(name(e.editor_id))+' · '+new Date(e.updated_at).toLocaleString('he-IL',{timeZone:boot.timezone})+'<br>חלוקה שמורה: '+Object.entries(e.parts).map(([p,v])=>esc(name(p))+' '+money(v)).join(' · '):'חלוקה שווה בין '+detail.group.members.length+' משתתפים פעילים · נרשם על ידי '+esc(boot.user.name))+'</p>'+(write?'<div class="full row between"><button class="primary" type="submit">שמירת הוצאה</button>'+(e?'<button class="delete-button" type="button" data-delete-expense="'+e.id+'">מחיקת הוצאה</button>':'')+'</div>':'<p class="full">צפייה בלבד · '+(detail.status.closed?'החודש סגור':'אינך חבר בקבוצה')+'</p>')+'</form>');
  }
  function receiptFields(expense,write) {
    const attached=expense?.receipt;
    const view=attached?'<button type="button" class="receipt-preview" data-receipt="'+esc(expense.id)+'" aria-haspopup="dialog" aria-controls="receipt-dialog"><img src="api/receipts/'+encodeURIComponent(expense.id)+'" alt="תמונת החשבונית המצורפת"><span>פתיחת החשבונית</span></button>':'';
    const input=write?'<label class="full">צילום חשבונית <span class="sub">אפשר לצלם או לבחור תמונה (JPG, PNG או WebP, עד 5MB)</span><input type="file" name="receipt" accept="image/jpeg,image/png,image/webp"></label>':'';
    const expiry=attached?'<p class="sub">מועד מחיקה מתוכנן: '+esc(new Date(attached.expires_at).toLocaleDateString('he-IL',{timeZone:boot.timezone}))+'</p>':'';
    const remove=attached&&write?'<label class="check full"><input type="checkbox" name="remove_receipt"> הסרת החשבונית</label>':'';
    return '<div class="receipt-section full">'+view+expiry+input+remove+'<p class="sub">תמונות חשבוניות נמחקות אוטומטית לאחר שישה חודשים ממועד הצירוף. פרטי ההוצאה נשמרים.</p></div>';
  }
  function createReceiptViewer() {
    const dialog=$('receipt-dialog'), stage=$('receipt-stage'), image=$('receipt-image');
    const status=$('receipt-status'), retry=$('receipt-retry'), pointers=new Map();
    const zoomIn=$('receipt-zoom-in'), zoomOut=$('receipt-zoom-out'), fit=$('receipt-fit');
    let scale=1, x=0, y=0, width=0, height=0, ready=false, opener=null;
    const center=points=>({x:points.reduce((sum,p)=>sum+p.x,0)/points.length,y:points.reduce((sum,p)=>sum+p.y,0)/points.length});
    const distance=points=>Math.hypot(points[1].x-points[0].x,points[1].y-points[0].y);
    function draw() {
      const sw=stage.clientWidth, sh=stage.clientHeight;
      x=width*scale<=sw?(sw-width*scale)/2:Math.min(0,Math.max(sw-width*scale,x));
      y=height*scale<=sh?(sh-height*scale)/2:Math.min(0,Math.max(sh-height*scale,y));
      image.style.transform='translate('+x+'px,'+y+'px) scale('+scale+')';
      $('receipt-zoom').textContent=Math.round(scale*100)+'%';
      zoomIn.disabled=!ready||scale>=8;
      zoomOut.disabled=!ready||scale<=1;
      fit.disabled=!ready;
      stage.classList.toggle('is-zoomed',ready&&scale>1);
    }
    function fitImage() {
      if(!ready||!dialog.open)return;
      const ratio=Math.min(stage.clientWidth/image.naturalWidth,stage.clientHeight/image.naturalHeight,1);
      width=image.naturalWidth*ratio;height=image.naturalHeight*ratio;
      image.style.width=width+'px';image.style.height=height+'px';
      scale=1;x=0;y=0;draw();
    }
    function zoom(value, point={x:stage.clientWidth/2,y:stage.clientHeight/2}) {
      if(!ready)return;
      const next=Math.min(8,Math.max(1,value)), factor=next/scale;
      x=point.x-(point.x-x)*factor;y=point.y-(point.y-y)*factor;
      scale=next;draw();
    }
    function loadImage(id) {
      ready=false;pointers.clear();image.hidden=true;retry.hidden=true;
      stage.setAttribute('aria-busy','true');status.textContent='טוען את החשבונית…';draw();
      // Keep the current origin and Ingress prefix, including remote access through a tunnel.
      image.src=new URL('api/receipts/'+encodeURIComponent(id),document.baseURI).href;
    }
    image.addEventListener('load',()=>{
      if(!dialog.open)return;
      ready=true;image.hidden=false;stage.setAttribute('aria-busy','false');
      status.textContent='אפשר להגדיל בשתי אצבעות או בכפתורים, ולגרור את התמונה המוגדלת.';
      fitImage();
    });
    image.addEventListener('error',()=>{
      if(!dialog.open)return;
      ready=false;image.hidden=true;stage.setAttribute('aria-busy','false');draw();retry.hidden=false;
      status.textContent='לא ניתן לטעון את החשבונית. ייתכן שפג תוקפה או שהחיבור נותק.';
    });
    zoomIn.addEventListener('click',()=>zoom(scale*1.5));
    zoomOut.addEventListener('click',()=>zoom(scale/1.5));
    fit.addEventListener('click',fitImage);
    retry.addEventListener('click',()=>loadImage(dialog.dataset.receipt));
    $('receipt-close').addEventListener('click',()=>dialog.close());
    dialog.addEventListener('close',()=>{
      ready=false;pointers.clear();image.removeAttribute('src');image.hidden=true;
      if(opener?.isConnected)opener.focus();
      opener=null;
    });
    stage.addEventListener('pointerdown',event=>{
      if(!ready||(event.pointerType==='mouse'&&event.button!==0))return;
      event.preventDefault();
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
      stage.setPointerCapture(event.pointerId);
    });
    stage.addEventListener('pointermove',event=>{
      if(!pointers.has(event.pointerId))return;
      event.preventDefault();
      const previous=[...pointers.values()];
      pointers.set(event.pointerId,{x:event.clientX,y:event.clientY});
      const current=[...pointers.values()], before=center(previous), after=center(current);
      if(current.length===2){
        const oldDistance=distance(previous), bounds=stage.getBoundingClientRect();
        if(oldDistance>0)zoom(scale*distance(current)/oldDistance,{x:before.x-bounds.left,y:before.y-bounds.top});
      }
      x+=after.x-before.x;y+=after.y-before.y;draw();
    });
    for(const type of ['pointerup','pointercancel','lostpointercapture']){
      stage.addEventListener(type,event=>pointers.delete(event.pointerId));
    }
    stage.addEventListener('wheel',event=>{
      if(!ready)return;
      event.preventDefault();
      const bounds=stage.getBoundingClientRect();
      zoom(scale*Math.exp(-event.deltaY*.002),{x:event.clientX-bounds.left,y:event.clientY-bounds.top});
    },{passive:false});
    stage.addEventListener('dblclick',event=>{
      const bounds=stage.getBoundingClientRect();
      zoom(scale>1?1:2,{x:event.clientX-bounds.left,y:event.clientY-bounds.top});
    });
    stage.addEventListener('keydown',event=>{
      if(!ready)return;
      if(['+','=','-','0','Home','ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key))event.preventDefault();
      if(event.key==='+'||event.key==='=')zoom(scale*1.5);
      if(event.key==='-')zoom(scale/1.5);
      if(event.key==='0'||event.key==='Home')fitImage();
      if(event.key==='ArrowLeft')x+=40;
      if(event.key==='ArrowRight')x-=40;
      if(event.key==='ArrowUp')y+=40;
      if(event.key==='ArrowDown')y-=40;
      draw();
    });
    new ResizeObserver(()=>{pointers.clear();fitImage();}).observe(stage);
    return {open(id,button){
      if(!detail?.expenses.some(expense=>expense.id===id&&expense.receipt))return;
      opener=button;dialog.dataset.receipt=id;
      if(!dialog.open)dialog.showModal();
      loadImage(id);
    }};
  }
  function readReceipt(file) {
    if(file.size>5*1024*1024)throw new Error('תמונת החשבונית גדולה מדי. הגודל המרבי הוא 5MB');
    return new Promise((resolve,reject)=>{const reader=new FileReader();reader.onload=()=>resolve(String(reader.result).split(',')[1]);reader.onerror=()=>reject(new Error('לא ניתן לקרוא את התמונה'));reader.readAsDataURL(file);});
  }
  function newGroup() {
    if(!boot)return;
    modal('פתיחת קבוצה חדשה','<form id="group-create" class="form"><label class="full">שם הקבוצה<input name="name" required maxlength="60" placeholder="למשל: הדירה"></label><fieldset class="full"><legend>משתתפים</legend>'+boot.users.filter(u=>!u.guest).map(u=>'<label class="member-choice"><input type="checkbox" name="members" value="'+u.id+'" '+(u.id===boot.user.id?'checked disabled':'')+'>'+esc(u.name)+(u.id===boot.user.id?' · מנהל/ת':'')+'</label>').join('')+'<div id="new-guests" class="stack"></div><div class="guest-entry"><label>הוספת משתתף אורח<input id="guest-name" maxlength="60" placeholder="שם האורח"></label><button type="button" id="draft-guest-add">הוספה</button></div></fieldset><label class="check full"><input type="checkbox" name="private" checked> הסתר ממי שאינו חבר בקבוצה</label><p class="sub full">יוצר הקבוצה מוגדר אוטומטית כמנהל. ניתן להוסיף משתתפים בהמשך מתוך הגדרות הקבוצה.</p><div class="full"><button class="primary" type="submit">יצירת קבוצה</button></div></form>');
  }
  async function profileSettings() {
    await runLoading(async()=>{
      let persons=[], error='';
      try { persons=await api('api/profile/persons'); } catch(e) { error=e.message; }
      const options=persons.map(p=>'<option value="'+esc(p.entity_id)+'" '+(!p.linked?'disabled':'')+' '+(p.entity_id===boot.user.person_entity?'selected':'')+'>'+esc(p.name)+' ('+esc(p.entity_id)+')'+(!p.linked?' · לא מקושר לחשבון':'')+(p.own?' · אני':'')+'</option>').join('');
       modal('הגדרות פרופילים','<div class="stack"><p class="sub">בחרו ישות Person המקושרת לחשבון Home Assistant. בעל החשבון יזוהה אוטומטית בכניסה.</p>'+(error?'<p class="error">'+esc(error)+'</p>':!persons.some(p=>p.linked)?'<p class="sub">לא נמצאה ישות Person המקושרת לחשבון. יש לקשר חשבון בהגדרות אנשים ב־Home Assistant.</p>':'<form id="profile-person" class="form"><label>כינוי<input name="nickname" required maxlength="60"></label><label>ישות Person<select name="person_entity" required>'+options+'</select></label><div class="full"><button class="primary" type="submit">שמירת פרופיל</button></div></form>')+'</div>');
    });
  }
  async function saveProfile(body) {
    if(busy)return;
    if(profilePending && JSON.stringify({...body,request_id:profilePending.request_id})!==JSON.stringify(profilePending)){
      $('dialog-error').textContent='הבקשה הקודמת לא אושרה. יש לנסות שוב עם אותם פרטים כדי למנוע כפילות.';return;
    }
    profilePending ||= {...body,request_id:crypto.randomUUID()};
    await runLoading(async()=>{
      try { await api('api/profile',{method:'POST',headers:{'Content-Type':'application/json','X-HomeBill':'1'},body:JSON.stringify(profilePending)}); }
      catch(e){if(e.status && e.status<500)profilePending=null;$('dialog-error').textContent=e.message;throw e;}
      profilePending=null;$('dialog').close();
      try { await load();notice('הפרופיל נשמר. אפשר להוסיף אותו לקבוצה מתוך הגדרות הקבוצה.'); }
      catch {notice('הפרופיל נשמר, אך רענון הנתונים נכשל. יש ללחוץ על רענון.',true);}
    });
  }
  function paymentDialog(index) {
    const t=detail.totals.transfers[index];if(!t||!detail.group.is_member)return;
    modal('תיעוד החזר','<form id="payment-form" class="form" data-from="'+t.from_id+'" data-to="'+t.to_id+'"><p class="full">'+esc(name(t.from_id))+' אל '+esc(name(t.to_id))+' · עבור '+currentMonth()+'</p><label>סכום שהועבר בשקלים<input name="amount" type="number" min="0.01" step="0.01" max="'+t.amount/100+'" value="'+(t.amount/100).toFixed(2)+'" required></label>'+dateField(today())+'<p class="sub full">יש לתעד רק אחרי שההעברה בוצעה בפועל. HomeBill אינה מעבירה כסף.</p><div class="full"><button type="submit" class="primary">אישור תיעוד ההחזר</button></div></form>');
  }
  function closeMonth() {
    const t=detail.totals,closed=!!detail.status.closed;
    modal(closed?'פתיחת חודש מחדש':'בדיקה לפני סגירת חודש','<form id="month-form" class="stack"><p>'+esc(detail.group.name)+' · '+currentMonth()+' · '+detail.expenses.length+' הוצאות · '+money(t.total)+'</p><div>'+t.people.map(p=>'<p>'+esc(name(p))+': חלק '+money(t.shares[p])+' · '+balanceText(t.balances[p])+'</p>').join('')+'</div><p class="sub">'+(closed?'עריכת ההוצאות תשנה את היתרות. החזרים שכבר תועדו יישמרו.':'סגירת החודש תנעל את ההוצאות. אפשר להמשיך לתעד החזרים; סגירה אינה אישור שהחובות שולמו.')+'</p><button class="primary" type="submit">'+(closed?'אישור פתיחה מחדש':'אישור סגירת חודש')+'</button></form>');
  }
  function cents(value) {
    if(!/^\d+(\.\d{1,2})?$/.test(value))throw new Error('יש להזין סכום חיובי עם עד שתי ספרות אחרי הנקודה');
    const [whole,fraction='']=value.split('.'),result=Number(whole)*100+Number(fraction.padEnd(2,'0'));
    if(!Number.isSafeInteger(result)||result<=0||result>100000000)throw new Error('סכום לא תקין');
    return result;
  }
  $('back-button').addEventListener('click',()=>{
    try {
      const host=window.top;
      if(host.history.length>1) host.history.back();
      else if(host!==window) host.location.assign('/');
    } catch {
      window.history.back();
    }
  });
  $('menu-button').addEventListener('click',()=>{if(!busy)$('menu-dialog').showModal();});
  $('menu-close').addEventListener('click',()=>$('menu-dialog').close());
  $('menu-dialog').addEventListener('click',event=>{if(event.target.closest('#profiles,#settings-button,#new-group,#refresh'))$('menu-dialog').close();},true);
  $('refresh').addEventListener('click',refresh);
  $('profiles').addEventListener('click',profileSettings);
  $('new-group').addEventListener('click',newGroup);
  $('group').addEventListener('change',()=>{settings=false;selected=null;runLoading(()=>load($('group').value));});
  const monthInput = $('month');
  if (monthInput.type === 'month' && monthInput.showPicker) {
    monthInput.parentElement.classList.add('enhanced');
    monthInput.addEventListener('click', () => {
      try {
        monthInput.showPicker();
      } catch {
        monthInput.parentElement.classList.remove('enhanced');
      }
    });
  }
  $('month').addEventListener('change',()=>{if(/^\d{4}-\d{2}$/.test(currentMonth()))runLoading(()=>load());});
  $('settings-button').addEventListener('click',()=>{if(detail?.group.is_admin){settings=!settings;render();}});
  $('add').addEventListener('click',()=>{if(canEdit())expenseDialog();});
  $('settle-button').addEventListener('click',()=>{showSettlement=!showSettlement;renderSettlement();});
  $('close-button').addEventListener('click',()=>{if(detail?.group.is_admin)closeMonth();});
  const receiptViewer=createReceiptViewer();
  $('dialog-close').addEventListener('click',()=>{$('dialog').close();calendar=null;});
  $('retry').addEventListener('click',submitPending);
  document.addEventListener('click',async event=>{
    const b=event.target.closest('button');if(!b||busy)return;
    const d=b.dataset;
    if(d.receipt){receiptViewer.open(d.receipt,b);return;}
    if(b.id==='draft-guest-add'){
      const input=$('guest-name'), value=input.value.trim();
      if(!value)return;
      const row=document.createElement('div');row.className='draft-guest';
      const hidden=document.createElement('input');hidden.type='hidden';hidden.name='guests';hidden.value=value;
      const label=document.createElement('span');label.textContent=value+' · אורח';
      const remove=document.createElement('button');remove.type='button';remove.textContent='הסרה';remove.addEventListener('click',()=>row.remove());
      row.append(hidden,label,remove);$('new-guests').append(row);input.value='';input.focus();
    }
    if(d.person){selected=d.person;render();}
    if(d.expense)expenseDialog(d.expense);
    if(d.hideSettings){settings=false;render();}
    if(d.remove&&detail.group.is_admin)modal('הסרה מהקבוצה','<form id="member-remove" class="stack" data-user="'+d.remove+'"><p>להסיר את '+esc(name(d.remove))+' מהקבוצה?</p><p class="sub">ההוצאות והחובות הקיימים יישמרו. המשתתף לא ייכלל בהוצאות חדשות, ובקבוצה מוסתרת הגישה שלו תופסק.</p><button type="submit" class="primary">אישור הסרה מהקבוצה</button></form>');
    if(d.payment!==undefined)paymentDialog(Number(d.payment));
    if(d.deleteExpense&&canEdit()){
      const expense=detail.expenses.find(e=>e.id===d.deleteExpense);
      if(expense)modal('מחיקת הוצאה','<form id="expense-delete" class="stack" data-id="'+expense.id+'"><p>למחוק את '+esc(expense.name)+' בסך '+money(expense.amount)+'?</p><p class="sub">היתרות וההתחשבנות יתעדכנו. החזרים שכבר תועדו יישארו ברישומים. הפעולה תופיע בהיסטוריית השינויים.</p><div class="row"><button class="delete-button" type="submit">אישור מחיקה</button><button type="button" data-expense="'+expense.id+'">ביטול</button></div></form>');
    }
    if(d.calendar){if(calendar){$('calendar').hidden=true;$('date-button').setAttribute('aria-expanded','false');calendar=null;}else{calendar=$('chosen-date').value.slice(0,7)||today().slice(0,7);renderCalendar();}}
    if(d.calStep&&calendar){const [y,m]=calendar.split('-').map(Number);calendar=new Date(Date.UTC(y,m-1+Number(d.calStep),1)).toISOString().slice(0,7);renderCalendar();}
    if(d.day&&calendar){$('chosen-date').value=d.day;$('date-button').innerHTML='<span>'+displayDate(d.day)+'</span><span aria-hidden="true">▦</span>';$('calendar').hidden=true;$('date-button').setAttribute('aria-expanded','false');calendar=null;$('date-button').focus();}
    if(d.today&&calendar){calendar=today().slice(0,7);renderCalendar();}
    if(d.hideCalendar){$('calendar').hidden=true;$('date-button').setAttribute('aria-expanded','false');calendar=null;$('date-button').focus();}
    if(b.id==='audit-button')await runLoading(async()=>{
      const rows=await api('api/groups/'+detail.group.id+'/audit');
      const labels={'group.create':'פתיחת קבוצה','group.update':'עדכון הגדרות','member.add':'הוספת משתתף','member.remove':'הסרת משתתף','guest.add':'יצירת משתתף ללא חשבון','expense.add':'הוספת הוצאה','expense.update':'עריכת הוצאה','expense.delete':'מחיקת הוצאה','month.close':'סגירת חודש','month.reopen':'פתיחת חודש','payment.add':'תיעוד החזר'};
      modal('היסטוריית שינויים','<div class="stack">'+rows.map(r=>{const info=JSON.parse(r.detail),after=info.after||info;return '<div class="audit-row"><p>'+esc(labels[r.action]||r.action)+' · '+esc(name(r.actor_id))+'</p><p class="sub">'+new Date(r.created_at).toLocaleString('he-IL',{timeZone:boot.timezone})+(after.name?' · '+esc(after.name):'')+(after.month?' · '+esc(after.month):'')+(after.amount?' · '+money(after.amount):'')+'</p></div>';}).join('')+'</div>');
    });
  });
  document.addEventListener('keydown',event=>{
    if(event.target.id==='guest-name'&&event.key==='Enter'){
      event.preventDefault();$('draft-guest-add').click();
    }
  });
  document.addEventListener('submit',async event=>{
    event.preventDefault();if(busy)return;
    const f=event.target,data=new FormData(f),id=f.id;
    try {
      if(id==='group-create'){
        const guests=data.getAll('guests'), unadded=$('guest-name').value.trim();
        if(unadded)guests.push(unadded);
        execute('group.create',{name:data.get('name'),private:data.has('private'),members:data.getAll('members'),guests},true);
      }
      if(id==='profile-person')saveProfile({kind:'person',nickname:data.get('nickname'),person_entity:data.get('person_entity')});
      if(id==='group-settings')execute('group.update',{name:data.get('name'),private:data.has('private')});
      if(id==='member-add')execute('member.add',{user_id:data.get('user_id')});
      if(id==='guest-add')execute('guest.add',{name:data.get('name')});
      if(id==='member-remove')execute('member.remove',{user_id:f.dataset.user});
      if(id==='expense-delete')execute('expense.delete',{id:f.dataset.id});
      if(id==='expense-form'){
        if(!data.get('date').startsWith(currentMonth()+'-'))throw new Error('יש לבחור תאריך בחודש הנבחר');
        const payload={name:data.get('name'),date:data.get('date'),month:currentMonth(),amount:cents(data.get('amount')),payer_id:data.get('payer_id')};
        if(f.dataset.id)payload.id=f.dataset.id;
        const file=data.get('receipt');
        if(file && file.size){
          if(data.has('remove_receipt'))throw new Error('יש לבחור תמונה חדשה או להסיר את החשבונית, לא את שניהם');
          busy=true;
          try { payload.receipt=await readReceipt(file); } finally { busy=false; }
        } else if(data.has('remove_receipt'))payload.remove_receipt=true;
        selected=payload.payer_id;execute(f.dataset.id?'expense.update':'expense.add',payload);
      }
      if(id==='payment-form')execute('payment.add',{month:currentMonth(),date:data.get('date'),amount:cents(data.get('amount')),from_id:f.dataset.from,to_id:f.dataset.to});
      if(id==='month-form')execute(detail.status.closed?'month.reopen':'month.close',{month:currentMonth()});
    }catch(error){$('dialog-error').textContent=error.message;notice(error.message,true);}
  });
  runLoading(async()=>{await load();notice('');});
})();
