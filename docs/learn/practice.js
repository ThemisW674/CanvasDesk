// Only injected into the offline practice frame. No project or user storage.
const inMemory=()=>{
  const items=new Map();
  return {getItem:k=>items.get(k)??null,setItem:(k,v)=>items.set(k,String(v)),removeItem:k=>items.delete(k)};
};
const localStorage=inMemory(),sessionStorage=inMemory();
window.addEventListener('load',()=>{
  document.querySelector('[aria-label="跳过引导"]')?.click();
  document.getElementById('newPageBtn').click();
  document.getElementById('ncName').value='项目跟踪';
  document.querySelector('#newCanvasDlg .tpl-card').click();
});
document.addEventListener('pointerdown',event=>{
  const el=event.target;
  const learn=el.closest('#dockWireBtn')?'wire':
    el.closest('#sideLibraryBtn,[data-dock-tab=blocks],.as-card')?'drop':
    el.closest('.block-drag-handle')?'move':
    el.closest('[data-dock-tab=combo]')?'reuse':
    el.closest('[data-dock-tab=code]')?'code':
    el.closest('button')?.textContent.includes('字段排版')?'fields':null;
  if(learn)parent.postMessage({learn},'*');
},true);
document.addEventListener('click',event=>{
  if(event.target.closest('button')?.textContent.trim()==='使用指南'){
    event.preventDefault();
    event.stopPropagation();
    parent.postMessage({learn:'help'},'*');
  }
},true);
