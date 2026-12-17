import {api} from '../shared/api.js';

const slides=[...document.querySelectorAll('.hero-slide')];
const categories=[
  {name:'Steel & Metal',short:'Steel',marker:'Illustrative surface inspection area',box:[49,27,16,19],scan:[24,43,31,39],steps:[['Capture','Position the steel part under consistent lighting.'],['Surface scan','Review the surface texture and finish.'],['Locate areas','Mark regions for closer visual review.'],['Classify findings','Compare visible marks with configured labels.'],['Verify quality','Check findings against product rules.'],],photo:'photo-1530124566582-a618bc2615dc',workflow:['photo-1581091226825-a6a2a5aee158','photo-1581092160562-40aa08e78837','photo-1567789884554-0b844b597180','photo-1492144534655-ae79c964c9d7','photo-1518770660439-4636190af475']},
  {name:'Metal Components',short:'Metal',marker:'Illustrative component inspection area',box:[35,35,19,24],scan:[21,29,37,45],steps:[['Capture part','Photograph the component from a clear angle.'],['Inspect surface','Review edges, joints and finish.'],['Locate areas','Highlight regions that may need attention.'],['Classify findings','Organize visible marks by configured type.'],['Verify quality','Apply the part’s acceptance criteria.']],photo:'photo-1581092160562-40aa08e78837',workflow:['photo-1530124566582-a618bc2615dc','photo-1567789884554-0b844b597180','photo-1581091226825-a6a2a5aee158','photo-1492144534655-ae79c964c9d7','photo-1518770660439-4636190af475']},
  {name:'Electronics',short:'Electronics',marker:'Illustrative board inspection area',box:[43,39,20,23],scan:[29,29,39,47],steps:[['Capture board','Keep components visible and in focus.'],['Analyse layout','Review the board and component positions.'],['Locate areas','Inspect solder joints and component regions.'],['Classify findings','Check configured labels such as missing parts.'],['Verify assembly','Compare findings with assembly requirements.']],photo:'photo-1518770660439-4636190af475',workflow:['photo-1550751827-4bd374c3f58b','photo-1516035069371-29a1b244cc32','photo-1523275335684-37898b6baf30','photo-1519389950473-47ba0277781c','photo-1581092160562-40aa08e78837']},
  {name:'Leaf, Plant & Wood',short:'Agriculture',marker:'Leaf spots · illustrative marking',box:[38,28,25,27],scan:[16,20,27,39],scanLabel:'Leaf surface comparison',hole:[57,49,13,17],steps:[['Capture plants','Capture healthy leaves, damaged foliage, stems or wood.'],['Analyse leaves','Review colour, spots, holes and surface texture.'],['Detect plant damage','Inspect leaf holes, stem damage and trunk cracks.'],['Classify visible signs','Group spots, holes, scratches and cracks by label.'],['Verify with review','Confirm plant or wood findings against criteria.']],photo:'photo-1725502075757-b341ac69b8e4',workflow:['photo-1497250681960-ef046c08a56e','photo-1500382017468-9049fed747ef','photo-1712053643064-f1b8f6451098','photo-1553147366-5bfa59901cbf','photo-1620567848881-5d60bef458b6']},
  {name:'Plastic Products',short:'Plastic',marker:'Illustrative product inspection area',box:[38,36,20,25],scan:[25,28,42,49],steps:[['Capture product','Frame the product and key surfaces.'],['Surface analysis','Review finish, shape and visible edges.'],['Locate areas','Mark cracks or marks for inspection.'],['Classify findings','Check configured packaging and product labels.'],['Verify quality','Compare the item with profile requirements.']],photo:'photo-1602143407151-7111542de6e8',workflow:['photo-1516035069371-29a1b244cc32','photo-1523275335684-37898b6baf30','photo-1558618666-fcd25c85cd64','photo-1581091226825-a6a2a5aee158','photo-1492144534655-ae79c964c9d7']}
];
let activeSlide=0;
slides.forEach((slide,index)=>slide.setAttribute('aria-hidden',index===0?'false':'true'));
function syncInspection(index){
  const item=categories[index],box=document.querySelector('.detection-box'),scan=document.querySelector('.scan-corners');
  document.querySelector('#hero-category').textContent=item.name;
  document.querySelector('#slide-caption').textContent=item.name.toUpperCase()+' INSPECTION';
  document.querySelector('#marker-label').textContent=item.marker;
  box.style.left=item.box[0]+'%';box.style.top=item.box[1]+'%';box.style.width=item.box[2]+'%';box.style.height=item.box[3]+'%';
  scan.style.left=item.scan[0]+'%';scan.style.top=item.scan[1]+'%';scan.style.width=item.scan[2]+'%';scan.style.height=item.scan[3]+'%';scan.style.bottom='auto';
  document.querySelector('#scan-label').textContent=item.scanLabel||'Inspection area';
  const agricultureMarker=document.querySelector('#agriculture-hole-marker');
  document.querySelector('.hero-visual').classList.toggle('is-agriculture',Boolean(item.hole));
  if(item.hole){agricultureMarker.style.left=item.hole[0]+'%';agricultureMarker.style.top=item.hole[1]+'%';agricultureMarker.style.width=item.hole[2]+'%';agricultureMarker.style.height=item.hole[3]+'%'}
  document.querySelector('.hero-visual').setAttribute('aria-label',slides[index].alt);
  document.querySelectorAll('[data-workflow-title]').forEach((el,i)=>el.textContent=item.steps[i][0]);
  document.querySelectorAll('[data-workflow-description]').forEach((el,i)=>el.textContent=item.steps[i][1]);
  document.querySelectorAll('[data-workflow-image]').forEach((el,i)=>{el.style.backgroundImage=`url("https://images.unsplash.com/${item.workflow[i]}?auto=format&fit=crop&w=440&q=82")`;el.setAttribute('aria-label',item.steps[i][0]+' image for '+item.name)});
  document.querySelector('.workflow').setAttribute('aria-label',item.name+' inspection workflow');
}
syncInspection(0);
if(slides.length>1&&!window.matchMedia('(prefers-reduced-motion: reduce)').matches){
  window.setInterval(()=>{
    document.querySelector('.hero-visual').classList.add('is-switching');
    document.querySelector('.workflow').classList.add('is-switching');
    slides[activeSlide].classList.remove('is-active');
    slides[activeSlide].setAttribute('aria-hidden','true');
    activeSlide=(activeSlide+1)%slides.length;
    slides[activeSlide].classList.add('is-active');
    slides[activeSlide].setAttribute('aria-hidden','false');
    syncInspection(activeSlide);
    window.setTimeout(()=>{document.querySelector('.hero-visual').classList.remove('is-switching');document.querySelector('.workflow').classList.remove('is-switching')},350);
  },3000);
}

// Show the API connection state without blocking the public landing page.
const footer=document.querySelector('footer');
const status=document.createElement('small');
status.className='api-status';
status.textContent='Checking VisionSort API…';
footer.append(status);
api('/api/health').then(()=>{
  status.textContent='VisionSort services are available.';
  status.classList.add('connected');
}).catch(()=>{
  status.textContent='Start an inspection after connecting to the VisionSort backend.';
});

// Make section links scroll smoothly while retaining normal keyboard navigation.
document.querySelectorAll('a[href^="#"]').forEach(link=>link.addEventListener('click',event=>{
  const target=document.querySelector(link.getAttribute('href'));
  if(target){event.preventDefault();target.scrollIntoView({behavior:'smooth',block:'start'});history.replaceState(null,'',link.getAttribute('href'));}
}));


