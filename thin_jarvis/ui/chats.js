'use strict';
window.JarvisChats=(()=>{
  let root,list,thread,heading,info,search,channel,older,exportLink,deleteButton,note;
  let selected=localStorage.getItem('jarvis-selected-chat')||null;
  let summaries=[],turns=[],nextBefore=null,signature='',listSignature='',busy=false,sequence=0;
  const channelName=c=>({voice:'Voice',local:'Text',telegram:'Telegram'})[c]||c;
  const active=()=>root?.isConnected&&state.view==='conversations';
  function renderList(){
    const nextSignature=JSON.stringify({summaries,selected});if(nextSignature===listSignature)return;listSignature=nextSignature;
    list.replaceChildren();
    if(!summaries.length){list.append(el('p','note','No saved sessions match. Try another search or channel.'));return;}
    for(const session of summaries){
      const b=button('',()=>select(session.id),'chat-choice');b.classList.toggle('selected',session.id===selected);b.setAttribute('aria-pressed',String(session.id===selected));
      const label=session.channels.map(channelName).join(' / ')||'Chat';
      add(b,el('span','chat-choice-channel',label+(session.current?' · Current session':'')),el('strong','',session.title),el('span','chat-choice-meta',session.turn_count+' exchanges · '+fmtDate(session.updated,true)),el('span','chat-choice-id','Session '+session.id.slice(-8)));
      list.append(b);
    }
  }
  function renderChat(summary){
    const contentSignature=JSON.stringify({summary,turns});if(signature===contentSignature)return;
    const expanded=info.querySelector('details')?.open||false;
    heading.textContent=summary.channels.map(channelName).join(' / ')+' chat';
    info.replaceChildren(el('p','note',summary.turn_count+' saved exchanges · '+summary.models.join(', ')));
    const details=el('details');details.open=expanded;add(details,el('summary','','Session information'),facts([['Session ID',summary.id],['First saved exchange',fmtDate(summary.started)],['Latest saved exchange',fmtDate(summary.updated)],['Continuity',summary.current?'Current conversation used by JARVIS':'Earlier saved conversation']]));info.append(details);
    exportLink.href='/api/export?session='+encodeURIComponent(summary.id);exportLink.hidden=false;deleteButton.hidden=false;
    const previousScroll=thread.scrollTop;const nearBottom=thread.scrollHeight-thread.clientHeight-previousScroll<100;const previousHeight=thread.scrollHeight;
    signature=contentSignature;thread.replaceChildren();
    if(!turns.length)thread.append(el('p','empty','This session has no retained exchanges yet. Recording settings and retention may limit what is available.'));
    for(const turn of turns){
      const exchange=el('article','chat-exchange');
      const input=el('div','chat-bubble owner');add(input,el('div','chat-speaker','YOU'),el('div','chat-message',turn.input||'Request text was not recorded.'),el('time','chat-time',fmtDate(turn.started)));exchange.append(input);
      const answer=el('div','chat-bubble assistant');add(answer,el('div','chat-speaker','JARVIS'),el('div','chat-message',turn.response||(turn.status==='running'?'Waiting for an answer…':turn.recording?.record_responses===false?'Answer recording was off.':'No answer was saved for this exchange.')));
      if(turn.error)answer.append(el('p','note warn',turn.error));
      if(turn.response_truncated)answer.append(el('p','note warn','Saved answer was limited to 64,000 characters.'));
      const meta=el('div','chat-message-meta');add(meta,badge(turn.status),turn.model?el('span','',turn.model):null,typeof turn.total_ms==='number'?el('span','',ms(turn.total_ms)):null,button('Request details',()=>openDetail(turn.id),'quiet'));
      answer.append(meta);exchange.append(answer);thread.append(exchange);
    }
    if(nearBottom&&!busy)thread.scrollTop=thread.scrollHeight;
    else if(busy)thread.scrollTop=previousScroll+(thread.scrollHeight-previousHeight);
    else thread.scrollTop=previousScroll;
  }
  async function loadSelected(appendOlder=false){
    if(!selected||!active())return;
    const id=selected;const params=new URLSearchParams();if(appendOlder&&nextBefore)params.set('before',nextBefore);
    const d=await api('/api/conversations/'+encodeURIComponent(id)+'?'+params);
    if(!active()||selected!==id)return;
    state.zone=d.timezone;
    if(appendOlder){turns=[...d.turns,...turns];nextBefore=d.next_before;}
    else{
      // Replace the newest page while retaining explicitly loaded older pages.
      const edge=d.turns[0]?.started;turns=[...turns.filter(t=>edge&&t.started<edge),...d.turns];
      if(!nextBefore||turns.length<=d.turns.length)nextBefore=d.next_before;
    }
    older.hidden=!nextBefore;renderChat(d.summary);
    note.textContent='Showing '+turns.length+' of '+d.total+' saved exchanges. Local commands without a provider session remain in Activity.';
  }
  async function select(id){
    if(busy)return;
    selected=id;localStorage.setItem('jarvis-selected-chat',id);turns=[];nextBefore=null;signature='';thread.replaceChildren(el('p','note','Loading conversation…'));renderList();
    try{await loadSelected();thread.scrollTop=thread.scrollHeight;}catch(e){if(active())thread.replaceChildren(el('p','note warn',e.message));}
  }
  async function refresh(){
    if(!active()||busy)return;
    const version=++sequence;const params=new URLSearchParams({q:search.value,channel:channel.value});
    try{
      const d=await api('/api/conversations?'+params);
      if(!active()||version!==sequence)return;
      summaries=d.sessions;state.zone=d.timezone;renderList();
      if(!summaries.some(s=>s.id===selected)){
        if(summaries.length)await select(summaries[0].id);
        else{selected=null;heading.textContent='Choose a session';info.replaceChildren();thread.replaceChildren(el('p','empty','No conversation is selected.'));exportLink.hidden=true;deleteButton.hidden=true;older.hidden=true;note.textContent='';signature='';nextBefore=null;turns=[];localStorage.removeItem('jarvis-selected-chat');}
      }else await loadSelected();
    }catch(e){if(active())toast(e.message);}
  }
  function confirmDeletion(count){
    return new Promise(resolve=>{
      const dialog=el('dialog','session-delete-dialog');dialog.setAttribute('aria-labelledby','session-delete-title');
      const title=el('h2','','Delete and reset this session?');title.id='session-delete-title';
      add(dialog,title,el('p','',count+' saved '+(count===1?'exchange':'exchanges')+' will be removed from Conversations and Activity. This cannot be undone here.'),
          el('p','note','JARVIS will stop using this conversation’s context. If it is the current session, the next request starts a fresh conversation. Saved memory, saved tasks and original Codex transcript files remain separate.'));
      const actions=el('div','actions');const cancel=button('Cancel',()=>dialog.close('cancel'));
      const remove=button('Delete session',()=>dialog.close('delete'),'danger');add(actions,cancel,remove);dialog.append(actions);
      dialog.addEventListener('close',()=>{const accepted=dialog.returnValue==='delete';dialog.remove();resolve(accepted);},{once:true});
      document.body.append(dialog);dialog.showModal();cancel.focus();
    });
  }
  async function deleteSelected(){
    if(!selected||busy)return;
    const id=selected;const summary=summaries.find(s=>s.id===id);
    const count=summary?.turn_count??turns.length;
    busy=true;sequence++;deleteButton.disabled=true;
    if(!await confirmDeletion(count)){busy=false;deleteButton.disabled=false;return;}
    try{
      const result=await post('/api/conversations/'+encodeURIComponent(id)+'/delete',{confirm:'RESET_AND_DELETE'});if(result.context_reset!==true)throw new Error('The conversation reset was not verified.');
      selected=null;turns=[];nextBefore=null;signature='';localStorage.removeItem('jarvis-selected-chat');
      if(active())thread.replaceChildren();
      toast('Conversation reset and session history deleted.');
      busy=false;
      await refresh();await loadActivity();
    }catch(e){toast(e.message);}
    finally{busy=false;deleteButton.disabled=false;}
  }
  async function mount(){
    turns=[];nextBefore=null;listSignature='';signature='';$('#other-view').replaceChildren();root=el('div','chat-layout');
    const side=el('section','chat-sessions');side.setAttribute('aria-label','Session chats');add(side,el('h2','','Session chats'),el('p','note','Choose a conversation to read its history.'));
    const searchLabel=el('label');add(searchLabel,el('span','sr-only','Search session chats'));search=el('input');search.type='search';search.placeholder='Search chats or messages…';search.setAttribute('aria-label','Search session chats');searchLabel.append(search);side.append(searchLabel);
    channel=el('select');channel.setAttribute('aria-label','Session channel');for(const [value,text] of [['','All channels'],['voice','Voice'],['local','Text'],['telegram','Telegram']]){const o=el('option','',text);o.value=value;channel.append(o);}side.append(channel);
    list=el('div','chat-session-list');side.append(list);
    let timer;search.addEventListener('input',()=>{clearTimeout(timer);timer=setTimeout(refresh,250);});channel.addEventListener('change',refresh);
    const main=el('section','chat-reader');main.setAttribute('aria-label','Conversation messages');const top=el('div','chat-reader-top');heading=el('h2','','Choose a session');exportLink=el('a','button quiet','Export this chat');exportLink.hidden=true;exportLink.download='jarvis-chat.json';deleteButton=button('Delete session',deleteSelected,'quiet danger');deleteButton.hidden=true;const actions=el('div','chat-header-actions');add(actions,exportLink,deleteButton);add(top,heading,actions);main.append(top);info=el('div','chat-info');main.append(info);
    older=button('Load earlier messages',async()=>{if(busy)return;busy=true;older.disabled=true;try{await loadSelected(true);}catch(e){toast(e.message);}finally{busy=false;older.disabled=false;}});older.hidden=true;main.append(older);
    thread=el('div','chat-thread');thread.setAttribute('aria-label','Saved messages');main.append(thread);note=el('p','chat-footnote');main.append(note);add(root,side,main);$('#other-view').append(root);await refresh();
  }
  return {mount,refresh,select};
})();
