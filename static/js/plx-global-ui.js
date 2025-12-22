// ===============================
// data-* 브릿지
// ===============================
document.addEventListener('click', (e) => {
  const btn = e.target.closest(
    '.js-global-play, .js-queue-add, .js-queue-next, .js-open-add-modal'
  );
  if (!btn || btn.dataset.id) return;

  const host =
    btn.closest('.plx-host') ||
    btn.closest('.track[data-id]') ||
    btn.closest('.tile[data-id]');

  if (!host?.dataset) return;

  ['id','spotifyUrl','title','artist','cover'].forEach(k => {
    if (host.dataset[k]) btn.dataset[k] = host.dataset[k];
  });
}, true);

// ===============================
// ⋯ 메뉴 토글
// ===============================
(function(){
  function closeAll(except){
    document.querySelectorAll('.plx-menu[data-open="1"]').forEach(m=>{
      if (m!==except){
        m.dataset.open="0";
        m.querySelector('.plx-menu-btn')?.setAttribute('aria-expanded','false');
      }
    });
  }

  document.addEventListener('click', e=>{
    const btn=e.target.closest('.plx-menu-btn');
    if(btn){
      const menu=btn.closest('.plx-menu');
      const open=menu.dataset.open!=="1";
      closeAll(menu);
      menu.dataset.open=open?"1":"0";
      btn.setAttribute('aria-expanded',open?'true':'false');
      return;
    }
    if(!e.target.closest('.plx-menu')) closeAll();
  });

  document.addEventListener('keydown', e=>{
    if(e.key==="Escape") closeAll();
  });
})();

// ===============================
// 플레이리스트 추가 모달
// ===============================
document.addEventListener('click', (e) => {
  const btn = e.target.closest('.js-open-add-modal');
  if (!btn || !window.IS_AUTH) return;

  const dialog = document.getElementById('plxAddDialog');
  if (!dialog) return;

  e.preventDefault();

  const data = btn.dataset;
  document.getElementById('plxAddTrackId').value = data.id;
  document.getElementById('plxAddTitle').textContent = data.title || '';
  document.getElementById('plxAddArtist').textContent = data.artist || '';

  const cover = document.getElementById('plxAddCover');
  if (data.cover) {
    cover.src = data.cover;
    cover.style.display = 'block';
  } else cover.style.display = 'none';

  dialog.showModal();
});

['plxAddCloseBtn','plxAddCancelBtn'].forEach(id=>{
  document.getElementById(id)?.addEventListener('click',()=>{
    document.getElementById('plxAddDialog')?.close();
  });
});