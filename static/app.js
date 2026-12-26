const csrf = document.querySelector('meta[name="csrf-token"]').content;
// Text is written in English here; the server supplies a translation when another language is chosen.
const translations = JSON.parse(document.getElementById('js-text').textContent);
const pageLanguage = document.documentElement.lang;
function t(text, values = {}) {
  return (translations[text] || text).replace(/\{(\w+)\}/g, (match, key) => key in values ? values[key] : match);
}
function showDate(key) {
  const [year, month, day] = key.split('-').map(Number);
  const date = new Date(2000, month - 1, 1);
  return `${day} ${date.toLocaleString(pageLanguage === 'th' ? 'th-TH' : 'en-US', {month: 'short'})} ${pageLanguage === 'th' ? year + 543 : year}`;
}
// Thai has no spaces between words, so the browser's dictionary finds them.
const thaiWords = window.Intl && Intl.Segmenter ? new Intl.Segmenter('th', {granularity: 'word'}) : null;
function numberOfWords(text) {
  if (thaiWords && /[\u0E00-\u0E7F]/.test(text)) {
    let total = 0;
    for (const part of thaiWords.segment(text)) if (part.isWordLike) total++;
    return total;
  }
  return text.trim() ? text.trim().split(/\s+/u).length : 0;
}
// Apply the guest-only visibility change to cached server templates as well.
if (!document.querySelector('.signed-in-profile') && document.getElementById('home-calendar')) {
  document.getElementById('home-calendar').remove();
  document.getElementById('calendar-milestone')?.remove();
  document.querySelectorAll('[data-calendar-details]').forEach(template=>template.remove());
}
let showCalendarDay=()=>{};
const homeCalendar=document.getElementById('home-calendar');
const upcoming=document.querySelector('.writer-deadlines');
if(homeCalendar && upcoming) {
  const agenda=homeCalendar.querySelector('.mini-day-agenda');
  upcoming.remove();upcoming.classList.remove('panel');
  const dayPanel=document.createElement('div');dayPanel.id='calendar-selected-day';
  while(agenda.firstChild)dayPanel.append(agenda.firstChild);
  const tabs=document.createElement('div');tabs.className='calendar-view-tabs';tabs.setAttribute('role','group');tabs.setAttribute('aria-label',t('Calendar view'));
  const upcomingButton=document.createElement('button'), dayButton=document.createElement('button');
  upcomingButton.type=dayButton.type='button';upcomingButton.textContent=t('Upcoming');dayButton.textContent=t('Selected day');
  upcoming.id='calendar-upcoming';upcomingButton.setAttribute('aria-controls',upcoming.id);dayButton.setAttribute('aria-controls',dayPanel.id);
  tabs.append(upcomingButton,dayButton);agenda.append(tabs,upcoming,dayPanel);
  function showDay(active) {
    upcoming.hidden=active;dayPanel.hidden=!active;
    upcomingButton.setAttribute('aria-pressed',String(!active));dayButton.setAttribute('aria-pressed',String(active));
  }
  upcomingButton.addEventListener('click',()=>showDay(false));dayButton.addEventListener('click',()=>showDay(true));
  showCalendarDay=()=>showDay(true);
  showDay(false);
}
const calendarDays=[...document.querySelectorAll('[data-calendar-day]')];
if(calendarDays.length) {
  const dialog=document.getElementById('calendar-milestone');
  const dateLabel=document.querySelector('[data-selected-calendar-date]');
  const agenda=document.querySelector('[data-selected-calendar-details]');
  const details=new Map([...document.querySelectorAll('[data-calendar-details]')].map(template=>[template.dataset.calendarDetails,template]));
  let selectedDate=dialog?.querySelector('[name="due"]').value || dateLabel?.dataset.selectedCalendarDate || calendarDays[0].dataset.calendarDay;
  const displayedMonth=calendarDays[0].dataset.calendarDay.slice(0,7);
  function renderDetails(container,key) {
    if(!container)return;
    container.replaceChildren();
    if(details.has(key))container.append(details.get(key).content.cloneNode(true));
    else {const empty=document.createElement('p');empty.className='calendar-empty-day';empty.textContent=key.slice(0,7)===displayedMonth?t('No plans for this day yet.'):t('Open that month in the calendar to see its plans.');container.append(empty);}
  }
  function selectDay(key) {
    selectedDate=key;
    calendarDays.forEach(button=>{const selected=button.dataset.calendarDay===key;button.classList.toggle('day-selected',selected);button.setAttribute('aria-pressed',String(selected));});
    if(dateLabel){dateLabel.dataset.selectedCalendarDate=key;dateLabel.textContent=showDate(key);}
    renderDetails(agenda,key);
    if(dialog){dialog.querySelector('[name="due"]').value=key;const heading=dialog.querySelector('[data-dialog-date]');if(heading)heading.textContent=showDate(key);renderDetails(dialog.querySelector('[data-dialog-details]'),key);}
  }
  function openDay(key) {selectDay(key);showCalendarDay();if(dialog){dialog.showModal();dialog.querySelector('[name="title"]').focus();}}
  document.addEventListener('click',event=>{
    if(event.target.closest('a'))return;
    const day=event.target.closest('[data-calendar-day],[data-calendar-cell]');
    if(!day)return;
    const key=day.dataset.calendarDay || day.dataset.calendarCell;
    selectDay(key);showCalendarDay();
    if(event.detail===0 && event.target.closest('[data-calendar-day]'))openDay(key);
  });
  document.addEventListener('dblclick',event=>{
    if(event.target.closest('a'))return;
    const day=event.target.closest('[data-calendar-day],[data-calendar-cell]');
    if(day)openDay(day.dataset.calendarDay || day.dataset.calendarCell);
  });
  document.querySelectorAll('[data-calendar-add]').forEach(button=>button.addEventListener('click',()=>openDay(selectedDate)));
  if(dialog)dialog.querySelector('[name="due"]').addEventListener('change',event=>selectDay(event.target.value));
  selectDay(selectedDate);
}
const eventBoard = document.querySelector('.chapter-timeline');
if (eventBoard) {
  let dragging = null, draggingChapter = null, busy = false;
  const status = document.getElementById('event-status');
  const snapshot = () => [...eventBoard.querySelectorAll('.chapter-group')].map(group => ({chapter_id: group.dataset.chapter ? Number(group.dataset.chapter) : null, ids:[...group.querySelectorAll('[data-event]')].map(card => Number(card.dataset.event))}));
  let saved = snapshot();
  const chapterGroups = () => [...eventBoard.querySelectorAll('.chapter-group')].filter(group => group.dataset.chapter);
  const savedChapters = chapterGroups();
  const chapterList=document.querySelector('.chapter-list');
  let draggingRow=null;
  const icon=name=>`<svg class="icon" aria-hidden="true"><use href="#i-${name}"></use></svg>`;
  const listRows=()=>chapterList ? [...chapterList.querySelectorAll('.chapter-list-item')] : [];
  if (chapterList) {
    chapterList.id='chapters';
    const help=document.createElement('p'); help.className='chapter-order-help'; help.setAttribute('role','status'); chapterList.before(help);
    for (const link of [...chapterList.querySelectorAll('a.chapter-row')]) {
      const match=new URL(link.href).pathname.match(/^\/chapters\/(\d+)$/);
      if(!match)continue;
      const row=document.createElement('div'); row.className='chapter-list-item'; row.dataset.chapter=match[1];
      const title=link.querySelector('strong').textContent;
      const handle=document.createElement('button'); handle.type='button'; handle.className='chapter-list-handle quiet'; handle.draggable=true; handle.innerHTML=icon('drag');handle.title=t('Drag to reorder'); handle.setAttribute('aria-label',`${t('Drag to reorder')}: ${title}`);
      const controls=document.createElement('div');controls.className='chapter-list-controls';
      for (const [direction,label,symbol] of [[-1,'earlier','up'],[1,'later','down']]) {
        const button=document.createElement('button');button.type='button';button.className='quiet';button.dataset.listShift=direction;button.innerHTML=icon(symbol);button.setAttribute('aria-label',t(`Move {title} ${label}`,{title}));controls.append(button);
      }
      const remove=document.createElement('button');remove.type='button';remove.className='quiet delete';remove.innerHTML=icon('trash');remove.title=t('Delete');remove.setAttribute('aria-label',t('Delete “{title}”',{title}));
      Object.assign(remove.dataset,{delete:`/chapters/${match[1]}/delete`,deleteTitle:title,deleteNote:t('Its text and pictures are deleted. Its events move to Unplaced on the story board.')});controls.append(remove);
      link.before(row);row.append(handle,link,controls);
    }
    const rows=listRows();
    if(rows.length){rows[0].querySelector('[data-list-shift="-1"]').disabled=true;rows[rows.length-1].querySelector('[data-list-shift="1"]').disabled=true;}
    function syncFromList() {
      for(const row of listRows()) {
        const group=chapterGroups().find(group=>group.dataset.chapter===row.dataset.chapter);
        eventBoard.insertBefore(group,eventBoard.querySelector('.new-chapter-drop'));
      }
      help.textContent=t('Saving…');
      persistChapters('chapters');
    }
    chapterList.addEventListener('click',event=>{
      const button=event.target.closest('[data-list-shift]');if(!button || busy)return;
      const row=button.closest('.chapter-list-item'), rows=listRows(), direction=Number(button.dataset.listShift), neighbor=rows[rows.indexOf(row)+direction];
      if(neighbor){chapterList.insertBefore(row,direction<0?neighbor:neighbor.nextSibling);syncFromList();}
    });
    chapterList.addEventListener('dragstart',event=>{
      if(busy || !event.target.closest('.chapter-list-handle')){event.preventDefault();return;}
      draggingRow=event.target.closest('.chapter-list-item');draggingRow.classList.add('dragging');event.dataTransfer.setData('text/plain',`chapter:${draggingRow.dataset.chapter}`);event.dataTransfer.effectAllowed='move';
    });
    chapterList.addEventListener('dragover',event=>{if(draggingRow && !busy)event.preventDefault();});
    chapterList.addEventListener('drop',event=>{
      if(!draggingRow || busy)return;event.preventDefault();
      const target=event.target.closest('.chapter-list-item'), moved=draggingRow;
      if(target===moved)return;
      if(target){chapterList.insertBefore(moved,event.clientY>target.getBoundingClientRect().top+target.offsetHeight/2?target.nextSibling:target);}else chapterList.append(moved);
      moved.classList.remove('dragging');draggingRow=null;syncFromList();
    });
    chapterList.addEventListener('dragend',()=>{if(draggingRow)draggingRow.classList.remove('dragging');draggingRow=null;});
  }
  function addEvent(group) {
    if (busy) return;
    const dialog = document.getElementById('new-beat');
    dialog.querySelector('[name="chapter_id"]').value = group ? group.dataset.chapter : '';
    dialog.showModal();
    dialog.querySelector('[name="title"]').focus();
  }
  eventBoard.addEventListener('dblclick', event => {
    if (event.target.closest('[data-event],button,a,input,select,textarea,[data-chapter-drag]')) return;
    addEvent(event.target.closest('.chapter-group'));
  });
  async function persistChapters(anchor='timeline') {
    busy = true;
    eventBoard.querySelectorAll('button').forEach(button => button.disabled=true);
    if(chapterList)chapterList.querySelectorAll('button').forEach(button=>button.disabled=true);
    status.textContent=t('Saving…');
    try {
      await post(`/api/stories/${eventBoard.dataset.story}/chapters/order`, {ids:chapterGroups().map(group => Number(group.dataset.chapter))});
      location.hash=anchor; location.reload();
    } catch(error) {
      for (const group of savedChapters) {
        eventBoard.insertBefore(group,eventBoard.querySelector('.new-chapter-drop'));
        const row=listRows().find(row=>row.dataset.chapter===group.dataset.chapter);if(row)chapterList.append(row);
      }
      status.textContent=`${error.message} ${t('The previous order is back. Reload before trying again.')}`;
      if(chapterList)chapterList.previousElementSibling.textContent=status.textContent;
    }
  }
  function offerChapter(card) {
    document.getElementById('dropped-event-id').value = card.dataset.event;
    document.getElementById('dropped-event-title').textContent = card.querySelector('h4').textContent;
    card.classList.remove('dragging');
    document.getElementById('chapter-from-event').showModal();
  }
  eventBoard.addEventListener('click', event => {
    if (busy) return;
    const add = event.target.closest('[data-add-event]');
    if (add) {addEvent(add.closest('.chapter-group')); return;}
    const shift = event.target.closest('[data-chapter-shift]');
    if (shift) {
      const groups=chapterGroups(), group=shift.closest('.chapter-group'), index=groups.indexOf(group), direction=Number(shift.dataset.chapterShift), neighbor=groups[index+direction];
      if (neighbor) {eventBoard.insertBefore(group,direction < 0 ? neighbor : neighbor.nextSibling); persistChapters();}
      return;
    }
    const button = event.target.closest('[data-chapter-from-event]');
    if (button && !busy) offerChapter(button.closest('[data-event]'));
  });
  function restore() {
    for (const group of saved) {
      const stack = eventBoard.querySelector(`[data-chapter="${group.chapter_id || ''}"] .event-stack`);
      for (const id of group.ids) stack.append(eventBoard.querySelector(`[data-event="${id}"]`));
    }
  }
  eventBoard.addEventListener('dragstart', event => {
    if (busy || event.target.closest('button,a,input,select,textarea')) {event.preventDefault(); return;}
    if (event.target.closest('[data-chapter-drag]')) {
      draggingChapter=event.target.closest('.chapter-group');
      event.dataTransfer.setData('text/plain',`chapter:${draggingChapter.dataset.chapter}`);
      event.dataTransfer.effectAllowed='move'; draggingChapter.classList.add('dragging'); return;
    }
    dragging = event.target.closest('[data-event]');
    if (dragging) {event.dataTransfer.setData('text/plain', dragging.dataset.event); event.dataTransfer.effectAllowed='move'; dragging.classList.add('dragging');}
  });
  eventBoard.addEventListener('dragend', () => {if(dragging) dragging.classList.remove('dragging'); if(draggingChapter) draggingChapter.classList.remove('dragging'); dragging=null; draggingChapter=null;});
  document.addEventListener('dragover', event => {
    if (dragging && !busy && !event.target.closest('.chapter-group')) event.preventDefault();
  });
  document.addEventListener('drop', event => {
    if (!dragging || busy || event.target.closest('.chapter-group')) return;
    event.preventDefault();
    offerChapter(dragging);
    dragging = null;
  });
  eventBoard.addEventListener('dragover', event => {
    if ((!dragging && !draggingChapter) || busy) return;
    event.preventDefault();
    const bounds = eventBoard.getBoundingClientRect();
    if (event.clientX > bounds.right-65) eventBoard.scrollLeft += 18;
    if (event.clientX < bounds.left+65) eventBoard.scrollLeft -= 18;
  });
  eventBoard.addEventListener('drop', async event => {
    event.preventDefault();
    const group = event.target.closest('.chapter-group');
    if (draggingChapter && !busy) {
      const moved=draggingChapter;
      if (group && group !== moved && group.dataset.chapter) {
        eventBoard.insertBefore(moved,event.clientX > group.getBoundingClientRect().left + group.offsetWidth/2 ? group.nextSibling : group);
      } else if (event.target.closest('.new-chapter-drop')) {
        eventBoard.insertBefore(moved,eventBoard.querySelector('.new-chapter-drop'));
      } else return;
      moved.classList.remove('dragging'); draggingChapter=null;
      await persistChapters(); return;
    }
    if (!dragging || !group || busy) return;
    const moved = dragging, stack=group.querySelector('.event-stack'), target=event.target.closest('[data-event]');
    if (target && target !== moved) stack.insertBefore(moved, event.clientY > target.getBoundingClientRect().top + target.offsetHeight/2 ? target.nextSibling : target);
    else if (!target) stack.append(moved);
    moved.classList.remove('dragging');
    busy=true;
    eventBoard.querySelectorAll('button').forEach(button => button.disabled=true);
    status.textContent=t('Saving…');
    try {
      await post(`/api/stories/${eventBoard.dataset.story}/events/order`, {groups:snapshot()});
      saved=snapshot();
      location.hash=`event-${moved.dataset.event}`;
      location.reload();
    } catch(error) {
      restore(); status.textContent=`${error.message} ${t('The previous order is back. Reload before trying again.')}`;
    }
  });
}
document.querySelectorAll('[data-portrait-input]').forEach(input => {
  const box=input.closest('.portrait-box'), crop=box.querySelector('.circle-crop'), canvas=crop.querySelector('canvas'), context=canvas.getContext('2d');
  const status=box.querySelector('.crop-status');
  canvas.width=360; canvas.height=320; canvas.tabIndex=0;
  let zoom=1, horizontal=50, vertical=50;
  let previewUrl, photo, pointer, generation=0;
  function geometry() {
    const side=Math.max(1,Math.floor(Math.min(photo.naturalWidth,photo.naturalHeight)/zoom));
    return {side, left:Math.round((photo.naturalWidth-side)*horizontal/100), top:Math.round((photo.naturalHeight-side)*vertical/100)};
  }
  function draw(changed=false) {
    if (!photo) return;
    const {side,left,top}=geometry();
    const scale=240/side;
    context.fillStyle='#161916'; context.fillRect(0,0,360,320);
    context.drawImage(photo,60-left*scale,40-top*scale,photo.naturalWidth*scale,photo.naturalHeight*scale);
    context.save(); context.beginPath(); context.rect(0,0,360,320); context.moveTo(300,160); context.arc(180,160,120,0,Math.PI*2);
    context.fillStyle='rgba(0,0,0,0.72)'; context.fill('evenodd'); context.restore();
    context.beginPath(); context.arc(180,160,120,0,Math.PI*2); context.lineWidth=2; context.strokeStyle='#fff'; context.stroke();
    crop.querySelector('[data-crop-level]').textContent=`${Math.round(zoom*100)}%`;
    crop.querySelector('[data-crop-out]').disabled=zoom<=1;
    crop.querySelector('[data-crop-in]').disabled=zoom>=5;
    crop.querySelector('[name="crop_x"]').value=left/photo.naturalWidth;
    crop.querySelector('[name="crop_y"]').value=top/photo.naturalHeight;
    crop.querySelector('[name="crop_size"]').value=side/Math.min(photo.naturalWidth,photo.naturalHeight);
    if (changed) {crop.querySelector('[name="crop_mode"]').value='1'; status.textContent=t('Photo ready. Save to apply it.'); box.dispatchEvent(new CustomEvent('cropchange', {bubbles: true, detail: canvas}));}
  }
  function load(url, isNew) {
    const current=++generation, image=new Image();
    if (isNew) input.setCustomValidity(t('Please wait for the portrait to load.'));
    image.onload=() => {
      if (current!==generation) return;
      photo=image; zoom=1; horizontal=50; vertical=50; crop.hidden=false;
      input.setCustomValidity(''); draw(isNew);
    };
    image.onerror=() => {
      if (current!==generation) return;
      photo=null; crop.hidden=true; status.textContent=t('This image could not be loaded. Please choose another image.');
      if (isNew) {input.setCustomValidity(t('Choose a readable PNG, JPEG, or WebP image.')); input.reportValidity();}
    };
    image.src=url;
  }
  function position(left,top,side) {
    const roomX=photo.naturalWidth-side, roomY=photo.naturalHeight-side;
    horizontal=roomX ? Math.max(0,Math.min(100,left/roomX*100)) : 50;
    vertical=roomY ? Math.max(0,Math.min(100,top/roomY*100)) : 50;
  }
  function changeZoom(factor) {
    if(!photo)return;
    const before=geometry(); zoom=Math.max(1,Math.min(5,zoom*factor));
    const after=geometry(); position(before.left+(before.side-after.side)/2,before.top+(before.side-after.side)/2,after.side); draw(true);
  }
  crop.querySelector('[data-crop-in]').addEventListener('click',()=>changeZoom(1.2));
  crop.querySelector('[data-crop-out]').addEventListener('click',()=>changeZoom(1/1.2));
  crop.querySelector('[data-crop-reset]').addEventListener('click',()=>{zoom=1;horizontal=50;vertical=50;draw(true);});
  canvas.addEventListener('wheel',event=>{if(!photo)return;event.preventDefault();changeZoom(Math.exp(-Math.max(-200,Math.min(200,event.deltaY))*0.002));},{passive:false});
  canvas.addEventListener('keydown',event=>{
    if(!photo)return;
    if(['+','=','-'].includes(event.key)){event.preventDefault();changeZoom(event.key==='-'?1/1.2:1.2);return;}
    const directions={ArrowLeft:[1,0],ArrowRight:[-1,0],ArrowUp:[0,1],ArrowDown:[0,-1]};
    if(!directions[event.key])return;
    event.preventDefault();const {left,top,side}=geometry(),[dx,dy]=directions[event.key];position(left+dx*side*0.04,top+dy*side*0.04,side);draw(true);
  });
  canvas.addEventListener('pointerdown', event=>{if(!photo)return; pointer={x:event.clientX,y:event.clientY,...geometry()};canvas.setPointerCapture(event.pointerId);});
  canvas.addEventListener('pointermove', event=>{
    if(!pointer || !photo)return;
    const scale=pointer.side/(canvas.getBoundingClientRect().width*240/360);
    position(pointer.left-(event.clientX-pointer.x)*scale,pointer.top-(event.clientY-pointer.y)*scale,pointer.side);
    draw(true);
  });
  canvas.addEventListener('pointerup',()=>pointer=null);
  canvas.addEventListener('pointercancel',()=>pointer=null);
  if (crop.dataset.existingSrc) load(crop.dataset.existingSrc,false);
  input.addEventListener('change', () => {
    generation++; photo=null; crop.hidden=true; crop.querySelector('[name="crop_mode"]').value='0'; status.textContent='';
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    const file = input.files[0];
    input.setCustomValidity(file && file.size > 1500000 ? t('Choose an image smaller than 1.5 MB.') : '');
    if (file && input.checkValidity()) {
      previewUrl=URL.createObjectURL(file); load(previewUrl,true);
    } else if (file) input.reportValidity();
    else if (crop.dataset.existingSrc) load(crop.dataset.existingSrc,false);
  });
});
async function post(url, payload) {
  const response = await fetch(url, {method:'POST', headers:{'Content-Type':'application/json','X-CSRFToken':csrf},body:JSON.stringify(payload)}).catch(() => {
    throw Object.assign(new Error(t('Could not save. Check your connection and try again.')), {offline: true});
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(data.error || t('Could not save. Check your connection and try again.'));
  }
  return response.json();
}
document.querySelectorAll('[data-open]').forEach(button => button.addEventListener('click', () => document.getElementById(button.dataset.open).showModal()));
document.querySelectorAll('[data-close]').forEach(button => button.addEventListener('click', () => button.closest('dialog').close()));
// One confirmation for everything that can be deleted. Listens on the page because the calendar adds buttons later.
document.addEventListener('click', event => {
  const button = event.target.closest('[data-delete]');
  if (!button) return;
  const dialog = document.getElementById('confirm-delete'), form = dialog.querySelector('form'), copy = dialog.querySelector('[data-copy]');
  const {delete: path, deleteTitle, deleteNote, deleteBack} = button.dataset;
  form.action = path;
  form.elements.return_to.value = deleteBack || '';
  dialog.querySelector('h2').textContent = t('Delete “{title}”?', {title: deleteTitle});
  dialog.querySelector('[data-note]').textContent = deleteNote || '';
  dialog.querySelector('[data-note]').hidden = !deleteNote;
  const story = path.match(/^\/stories\/\d+(?=\/delete$)/);
  copy.hidden = !story;
  if (story) copy.querySelector('a').href = `${story[0]}/download`;
  dialog.showModal();
});
const editor = document.querySelector('.editor');
if (editor) {
  const title = document.getElementById('chapter-title'), content = document.getElementById('content'), complete = document.getElementById('complete');
  const status = document.getElementById('save-status'), count = document.getElementById('word-count');
  let version = Number(editor.dataset.version), dirty = false, saving = false, timer, revision = 0, failed = false;
  let countTimer, countAtStart;
  const sitting = document.getElementById('sitting'), storyProgress = document.getElementById('story-progress');
  function showProgress(total) {
    countAtStart ??= total;
    const added = total - countAtStart, storyTotal = Number(storyProgress.dataset.other) + total;
    sitting.hidden = added <= 0;
    sitting.textContent = t('+{n} this sitting', {n: added.toLocaleString('en-US')});
    storyProgress.value = storyTotal;
    document.getElementById('story-words').textContent = storyTotal.toLocaleString('en-US');
    // About 250 words fill a page; each page adds an edge to the stack under the sheet.
    editor.style.setProperty('--pages', Math.min(12, Math.ceil(total / 250)));
  }
  // The sheet grows with the text where the browser cannot do it in CSS.
  function growSheet() {
    if (CSS.supports('field-sizing', 'content')) return;
    const top = scrollY;
    content.style.height = 'auto';
    content.style.height = `${content.scrollHeight}px`;
    scrollTo(scrollX, top);
  }
  content.addEventListener('input', growSheet);
  addEventListener('resize', growSheet);
  growSheet();
  function countWords() {
    const total = numberOfWords(content.value);
    count.textContent = t('{n} words', {n: total.toLocaleString('en-US')});
    showProgress(total);
    return total;
  }
  async function save() {
    clearTimeout(timer);
    if (saving || !dirty) return;
    if (!title.value.trim()) { status.textContent = t('Add a chapter title to save.'); return; }
    saving = true;
    const sentRevision = revision;
    status.textContent = t('Saving…');
    try {
      const data = await post(`/api/chapters/${editor.dataset.chapter}`, {title:title.value,content:content.value,complete:complete.checked,version,words:countWords()});
      version = data.version;
      if (data.cheer) celebrate({...data.cheer, small: true});
      dirty = revision !== sentRevision;
      failed = false;
      status.textContent = dirty ? t('Unsaved changes…') : t('All changes saved');
    } catch (error) {
      failed = true;
      status.textContent = error.offline ? t('No connection. Your draft is still here and saves when you are back online.') : `${error.message} ${t('Your draft is still here. Use Save now to try again.')}`;
      if (error.offline) timer = setTimeout(save, 10000);
    } finally {
      saving = false;
      if (dirty && !failed) timer = setTimeout(save, 700);
    }
  }
  [title, content, complete].forEach(input => input.addEventListener('input', () => {
    revision++; dirty = true;
    clearTimeout(countTimer); countTimer = setTimeout(countWords, 200);
    status.textContent = t('Unsaved changes…');
    clearTimeout(timer); timer = setTimeout(save, 800);
  }));
  // Other forms on this page leave it, so unsaved text goes first. A chapter being deleted must not be saved again.
  document.addEventListener('submit', async event => {
    const form = event.target;
    if (new URL(form.action).pathname === `/chapters/${editor.dataset.chapter}/delete`) {clearTimeout(timer); dirty = false; return;}
    if (!dirty && !saving) return;
    event.preventDefault();
    if (form.closest('dialog')) form.closest('dialog').close();
    failed = false;
    for (let tries = 0; (saving || dirty) && !failed && tries < 100; tries++) {await save(); await new Promise(resolve => setTimeout(resolve, 100));}
    if (!dirty) form.submit();
  });
  document.getElementById('save-now').addEventListener('click', save);
  addEventListener('online', save);
  document.getElementById('download').addEventListener('click', () => {
    const url = URL.createObjectURL(new Blob([`${title.value}\n\n${content.value}`], {type:'text/plain;charset=utf-8'}));
    const link = document.createElement('a'); link.href=url; link.download='chapter-draft.txt'; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  window.addEventListener('beforeunload', event => { if (dirty) {event.preventDefault(); event.returnValue='';} });
  countWords();
}
const board = document.querySelector('.board');
if (board) {
  const status = document.getElementById('board-status');
  let dragged, busy = false, invalid = false;
  function snapshot() { return Object.fromEntries([...board.querySelectorAll('.column')].map(column => [column.dataset.stage,[...column.querySelectorAll('.scene')].map(card => Number(card.dataset.id))])); }
  let saved = snapshot();
  function restore() {
    for (const [stage, ids] of Object.entries(saved)) for (const id of ids) {
      const card = board.querySelector(`[data-id="${id}"]`);
      board.querySelector(`[data-stage="${stage}"] .scene-list`).append(card);
      card.querySelector('select').value = stage;
    }
  }
  async function persist() {
    busy = true;
    board.querySelectorAll('button,select').forEach(input => input.disabled=true);
    status.textContent = 'Saving your scene garden…';
    const next = snapshot();
    try { await post(`/api/stories/${board.dataset.story}/board`,next); saved=next; status.textContent='Scene order saved'; }
    catch (error) {restore(); invalid=true; status.textContent=`${error.message} Reload the page before moving more scenes.`;}
    finally {busy=false; board.querySelectorAll('button,select').forEach(input => input.disabled=invalid);}
  }
  board.addEventListener('dragstart', event => {
    const card = event.target.closest('.scene');
    if (!card || busy || invalid || event.target.closest('select,button')) {event.preventDefault(); return;}
    dragged=card; event.dataTransfer.setData('text/plain',card.dataset.id); event.dataTransfer.effectAllowed='move'; card.classList.add('dragging');
  });
  board.addEventListener('dragend', () => { if(dragged) dragged.classList.remove('dragging'); dragged=null; });
  board.addEventListener('dragover', event => {if(dragged && !busy && !invalid) event.preventDefault();});
  board.addEventListener('drop', event => {
    event.preventDefault();
    const column = event.target.closest('.column');
    if(!dragged || !column || busy || invalid) return;
    const list=column.querySelector('.scene-list'), target=event.target.closest('.scene');
    if(target && target!==dragged) {const after=event.clientY > target.getBoundingClientRect().top + target.offsetHeight/2; list.insertBefore(dragged,after ? target.nextSibling : target);}
    else if(!target) list.append(dragged);
    dragged.querySelector('select').value=column.dataset.stage;
    persist();
  });
  board.addEventListener('change', event => {
    if(!event.target.matches('.move-scene') || busy || invalid) return;
    board.querySelector(`[data-stage="${event.target.value}"] .scene-list`).append(event.target.closest('.scene')); persist();
  });
  board.addEventListener('click', event => {
    const button=event.target.closest('[data-up],[data-down]');
    if(!button || busy || invalid) return;
    const card=button.closest('.scene');
    if(button.hasAttribute('data-up') && card.previousElementSibling) {card.previousElementSibling.before(card); persist();}
    else if(button.hasAttribute('data-down') && card.nextElementSibling) {card.nextElementSibling.after(card); persist();}
  });
}
// The box for a new stage name appears only when "Another stage name" is chosen.
document.querySelectorAll('[data-pen-name]').forEach(select => {
  const label = select.form.querySelector('.new-pen-name'), input = label.querySelector('input');
  function update(focus) {
    label.hidden = select.value !== 'new';
    input.required = !label.hidden;
    if (focus && !label.hidden) input.focus();
  }
  select.addEventListener('change', () => update(true));
  update(false);
});
// Click the month title to choose a month and year.
document.querySelectorAll('[data-month-picker]').forEach(picker => {
  const year = picker.querySelector('[data-picker-year]'), steps = [...picker.querySelectorAll('[data-year-step]')];
  const shownYear = year.value, shownMonth = picker.querySelector('[aria-current]')?.dataset.pickerMonth;
  function update() {
    picker.querySelectorAll('[data-picker-month]').forEach(link => {
      link.href = `/calendar?month=${year.value}-${link.dataset.pickerMonth}`;
      if (year.value === shownYear && link.dataset.pickerMonth === shownMonth) link.setAttribute('aria-current', 'true');
      else link.removeAttribute('aria-current');
    });
    steps[0].disabled = year.selectedIndex === 0;
    steps[1].disabled = year.selectedIndex === year.options.length - 1;
  }
  year.addEventListener('change', update);
  steps.forEach(button => button.addEventListener('click', () => {year.selectedIndex += Number(button.dataset.yearStep); update();}));
  document.addEventListener('click', event => {if (!picker.contains(event.target)) picker.open = false;});
  picker.addEventListener('keydown', event => {
    if (event.key === 'Escape' && picker.open) {picker.open = false; picker.querySelector('summary').focus();}
  });
  update();
});
// Pictures are made smaller here, so photos straight from a phone fit and upload quickly.
async function shrinkPicture(file) {
  const picture = await createImageBitmap(file, {imageOrientation: 'from-image'});
  const scale = Math.min(1, 1600 / Math.max(picture.width, picture.height)), canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(picture.width * scale)); canvas.height = Math.max(1, Math.round(picture.height * scale));
  const context = canvas.getContext('2d');
  context.fillStyle = '#fff'; context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  const blob = await new Promise(resolve => canvas.toBlob(resolve, 'image/jpeg', 0.85));
  return new File([blob], 'picture.jpg', {type: 'image/jpeg'});
}
document.querySelectorAll('[data-pictures]').forEach(box => {
  const input = box.querySelector('input'), previews = box.querySelector('.picture-previews'), status = box.querySelector('[role=status]'), form = box.closest('form');
  input.addEventListener('change', async () => {
    const buttons = [...form.querySelectorAll('button:not([type=button])')], chosen = [...input.files], ready = new DataTransfer();
    previews.replaceChildren();
    status.textContent = chosen.length ? t('Preparing pictures…') : '';
    buttons.forEach(button => {button.disabled = true;});
    let unreadable = 0;
    for (const file of chosen.slice(0, 8)) {
      try {ready.items.add(await shrinkPicture(file));} catch {unreadable++;}
    }
    input.files = ready.files;
    for (const file of ready.files) {
      const image = new Image(); image.alt = ''; image.src = URL.createObjectURL(file); image.addEventListener('load', () => URL.revokeObjectURL(image.src)); previews.append(image);
    }
    buttons.forEach(button => {button.disabled = false;});
    status.textContent = unreadable ? t('Some files are not pictures this browser can open. Try JPEG or PNG.') : chosen.length > 8 ? t('Only the first 8 pictures were kept.') : '';
    const title = form.querySelector('[data-optional-title]');
    if (title) title.required = !ready.files.length;
    if ('auto' in box.dataset && ready.files.length) {status.textContent = t('Uploading…'); form.requestSubmit();}
  });
});
const viewer = document.getElementById('picture-viewer');
let viewing = [], viewed = 0;
function showPicture(step) {
  viewed = (viewed + step + viewing.length) % viewing.length;
  const link = viewing[viewed], image = viewer.querySelector('img'), remove = viewer.querySelector('[data-delete]');
  image.src = link.href; image.alt = link.querySelector('img').alt;
  viewer.querySelector('[data-count]').textContent = `${viewed + 1} / ${viewing.length}`;
  viewer.querySelectorAll('[data-step]').forEach(button => {button.disabled = viewing.length < 2;});
  remove.dataset.delete = `/images/${link.dataset.picture}/delete`;
  remove.dataset.deleteBack = document.querySelector('.editor') ? 'chapter' : '';
}
document.addEventListener('click', event => {
  const link = event.target.closest('[data-picture]');
  if (!link || event.metaKey || event.ctrlKey) return;
  event.preventDefault();
  viewing = [...link.closest('[data-gallery]').querySelectorAll('[data-picture]')]; viewed = viewing.indexOf(link);
  showPicture(0); viewer.showModal();
});
viewer.addEventListener('click', event => {
  const step = event.target.closest('[data-step]');
  if (step) showPicture(Number(step.dataset.step)); else if (event.target === viewer) viewer.close();
});
viewer.addEventListener('keydown', event => {if (viewing.length > 1 && ['ArrowLeft', 'ArrowRight'].includes(event.key)) showPicture(event.key === 'ArrowLeft' ? -1 : 1);});
const calmMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
// Books follow the pointer, and the light on the cover moves with it.
document.querySelectorAll('[data-book]').forEach(place => {
  const book = place.querySelector('.volume');
  if (!calmMotion && matchMedia('(hover: hover)').matches) {
    place.addEventListener('pointermove', event => {
      const box = place.getBoundingClientRect();
      const x = Math.max(0, Math.min(1, (event.clientX - box.left) / box.width)), y = Math.max(0, Math.min(1, (event.clientY - box.top) / box.height));
      book.style.setProperty('--ry', `${(x - 0.5) * 34}deg`);
      book.style.setProperty('--rx', `${(0.5 - y) * 14}deg`);
      book.style.setProperty('--gx', `${x * 100}%`);
      book.style.setProperty('--gy', `${y * 100}%`);
    });
    place.addEventListener('pointerleave', () => ['--ry', '--rx', '--gx', '--gy'].forEach(name => book.style.removeProperty(name)));
  }
  // The name goes on the stand: on the book itself it would flatten the 3D.
  // The browser carries the element with this name across to the story page.
  if (place.matches('a')) place.addEventListener('click', () => {
    document.querySelectorAll('.book-stand').forEach(stand => {stand.style.viewTransitionName = '';});
    place.querySelector('.book-stand').style.viewTransitionName = 'open-book';
  });
});
document.querySelectorAll('[data-threads]').forEach(map => {
  const follow = id => {
    map.classList.toggle('following', Boolean(id));
    map.querySelectorAll('[data-thread]').forEach(part => part.classList.toggle('followed', part.dataset.thread === id));
  };
  for (const name of ['pointerover', 'focusin']) map.addEventListener(name, event => follow(event.target.closest('[data-thread]')?.dataset.thread));
  map.addEventListener('pointerleave', () => follow(null));
  map.addEventListener('focusout', () => follow(null));
  new IntersectionObserver((entries, observer) => {
    if (entries.some(entry => entry.isIntersecting)) {map.classList.add('draw'); observer.disconnect();}
  }, {threshold: 0.3}).observe(map);
});
const focusButton = document.getElementById('focus-mode');
if (focusButton) {
  const setFocus = on => {
    document.body.classList.toggle('focusing', on);
    focusButton.setAttribute('aria-pressed', String(on));
    focusButton.lastChild.textContent = ` ${on ? t('Leave focus') : t('Focus')}`;
    if (on) document.getElementById('content').focus({preventScroll: true});
  };
  focusButton.addEventListener('click', () => setFocus(!document.body.classList.contains('focusing')));
  document.addEventListener('keydown', event => {if (event.key === 'Escape' && document.body.classList.contains('focusing')) setFocus(false);});
}
// The section tabs show where you are on the story page.
const sectionTabs = [...document.querySelectorAll('.story-desk .story-tabs a[href^="#"]')];
if (sectionTabs.length) {
  let waiting = false;
  const mark = () => {
    waiting = false;
    let current = null;
    for (const tab of sectionTabs) if (document.querySelector(tab.getAttribute('href')).getBoundingClientRect().top < innerHeight * 0.4) current = tab;
    if (scrollY + innerHeight >= document.documentElement.scrollHeight - 4) current = sectionTabs.at(-1);
    for (const tab of sectionTabs) tab === current ? tab.setAttribute('aria-current', 'true') : tab.removeAttribute('aria-current');
  };
  addEventListener('scroll', () => {if (!waiting) {waiting = true; requestAnimationFrame(mark);}}, {passive: true});
  mark();
}
// Celebrations: trophies open a window, smaller things a message in the corner.
function confetti(parent) {
  if (calmMotion) return;
  const canvas = document.createElement('canvas'), context = canvas.getContext('2d'), colors = ['#e9b830', '#d9476a', '#2f7a5c', '#3a5187', '#f08a5d', '#fff4da'];
  canvas.className = 'confetti'; canvas.width = innerWidth; canvas.height = innerHeight; parent.append(canvas);
  const pieces = Array.from({length: 150}, (_, i) => ({x: innerWidth * (i % 2 ? 0.1 : 0.9), y: innerHeight * 0.75, dx: (i % 2 ? 1 : -1) * (3 + Math.random() * 13), dy: -9 - Math.random() * 13, size: 5 + Math.random() * 7, turn: Math.random() * 6, spin: Math.random() * 0.3 - 0.15, color: colors[i % colors.length]}));
  const start = performance.now(); let last = start;
  requestAnimationFrame(function draw(now) {
    const passed = Math.min(3, Math.max(0, now - last) / 16.7); last = now;
    context.clearRect(0, 0, canvas.width, canvas.height);
    context.globalAlpha = Math.min(1, Math.max(0, (3200 - now + start) / 700));
    for (const piece of pieces) {
      piece.dy += 0.36 * passed; piece.dx *= 1 - 0.018 * passed; piece.x += piece.dx * passed; piece.y += piece.dy * passed; piece.turn += piece.spin * passed;
      context.save(); context.translate(piece.x, piece.y); context.rotate(piece.turn); context.fillStyle = piece.color;
      context.fillRect(-piece.size / 2, -piece.size / 4, piece.size, piece.size / 2); context.restore();
    }
    if (now - start < 3200 && canvas.isConnected) requestAnimationFrame(draw); else canvas.remove();
  });
}
function celebrate(cheer) {
  const trophies = cheer.trophies.map(trophy => {
    const card = document.createElement('div'), art = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), use = document.createElementNS('http://www.w3.org/2000/svg', 'use'), name = document.createElement('strong'), text = document.createElement('p');
    art.setAttribute('class', `trophy-art tier-${trophy.tier}`); art.setAttribute('aria-hidden', 'true'); use.setAttribute('href', `#trophy-${trophy.kind}`); art.append(use);
    card.className = 'won-trophy'; name.textContent = trophy.name; text.textContent = trophy.text; card.append(art, name, text);
    return card;
  });
  if (cheer.small) {
    const message = document.createElement('div'), heading = document.createElement('strong'), note = document.createElement('p');
    message.className = 'cheer'; heading.textContent = cheer.heading; note.textContent = cheer.note; message.append(heading, note, ...trophies);
    document.getElementById('cheer-corner').append(message); setTimeout(() => message.remove(), 7000);
    confetti(document.body);
    return;
  }
  const dialog = document.getElementById('celebration');
  dialog.querySelector('h2').textContent = cheer.heading;
  dialog.querySelector('[data-note]').textContent = cheer.note; dialog.querySelector('[data-note]').hidden = !cheer.note;
  dialog.querySelector('.won').replaceChildren(...trophies);
  dialog.showModal();
  confetti(dialog);
}
const cheer = JSON.parse(document.getElementById('cheer').textContent);
if (cheer) celebrate(cheer);
