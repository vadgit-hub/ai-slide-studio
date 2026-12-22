"use strict";
const themes = {auto:"Выбор дизайнера", studio:"Студия · индиго", journal:"Журнал · терракота", night:"Ночной · графит", nature:"Ботаника · шалфей", amber:"Практикум · янтарь", plum:"Дискуссия · слива"};
const formats = {auto:"Автоматически", cover:"Обложка", image:"Иллюстрация", comparison:"Сопоставление", steps:"Шаги", diagram:"Схема", data:"Данные и доли", cards:"Карточки", quote:"Главный вопрос", conclusion:"Обсуждение"};
function combo(values, value, change) {
  const s = tag("select");
  for (const [k,v] of Object.entries(values)) s.add(new Option(v,k));
  s.value = value;
  s.onchange = () => change(s.value);
  return s;
}
function toggle(id, message, enabled) {
  const label = tag("label","check"), el = tag("input");
  el.type = "checkbox"; el.id = id; el.defaultChecked = enabled; el.checked = enabled;
  label.append(el, message);
  return label;
}
function seeDesign(page,item,photo) {
  const canvas = tag("canvas","layout");
  canvas.width=1280; canvas.height=720;
  canvas.setAttribute("aria-label","Предпросмотр композиции слайда");
  const ctx=canvas.getContext("2d");
  const image = new Image();
  function draw() {
    ctx.fillStyle="#"+page.bg;
    ctx.fillRect(0,0,1280,720);
    for(const [k,x,y,w,h,hex,pt,extra] of page.elements) {
      ctx.fillStyle="#"+hex;
      if(k==="photo") {
        if (image.naturalWidth) {
          const scale=Math.max(w/image.naturalWidth,h/image.naturalHeight);
          ctx.drawImage(image,(image.naturalWidth-w/scale)/2,(image.naturalHeight-h/scale)/2,w/scale,h/scale,x,y,w,h);
        }
      } else if(k==="rect") ctx.fillRect(x,y,w,h);
      else if(k==="round") {ctx.beginPath();ctx.roundRect(x,y,w,h,15);ctx.fill();}
      else if(k==="oval") {ctx.beginPath();ctx.ellipse(x+w/2,y+h/2,w/2,h/2,0,0,2*Math.PI);ctx.fill();}
      else if(["triangle","diamond","chevron"].includes(k)) {
        const path={triangle:[[0,1],[.5,0],[1,1]],diamond:[[0,.5],[.5,0],[1,.5],[.5,1]],chevron:[[0,0],[.65,0],[1,.5],[.65,1],[0,1],[.35,.5]]}[k];
        ctx.beginPath();
        path.forEach(([a,b])=>ctx.lineTo(x+a*w,y+b*h));
        ctx.closePath();ctx.fill();
      } else {
        const point=item.points[Number(k.slice(-1))-1]||"";
        const number=point.match(/(\d+(?:[.,]\d+)?)\s*%/);
        if(k.startsWith("bar")) {
          if(number)ctx.fillRect(x,y,w*Math.min(1,parseFloat(number[1].replace(",","."))/100),h);
          continue;
        }
        const text=k==="title"?item.heading:k==="tag"?extra:k.startsWith("value")?(number?number[0]:""):point;
        const strong=k==="title"||k.startsWith("value");
        let size=Math.round(pt*4/3),lines;
        for (;size>9;size--) {
          ctx.font=(strong||k==="tag"?"bold ":"")+size+"px "+(strong?page.font:"Arial")+", sans-serif";
          lines=[""];
          for (const word of text.split(/\s+/)) {
            const last=lines.length-1, line=(lines[last]+" "+word).trim();
            if(lines[last]&&ctx.measureText(line).width>w)lines.push(word);
            else lines[last]=line;
          }
          if (lines.length*size*1.16<=h)break;
        }
        ctx.textBaseline="middle";
        lines.forEach((line,i)=>ctx.fillText(line,x,y+h/2+(i-(lines.length-1)/2)*size*1.16,w));
      }
    }
  }
  draw();
  if (photo) {image.onload=draw;image.src="data:image/jpeg;base64,"+photo.image;}
  return canvas;
}
const product = {
  action: "Создать презентацию",
  files: [["slides.pptx", "Слайды с заметками"], ["speech.docx", "Текст выступления"]],
  init() {
    const panel=tag("div","card stack"), label=tag("label","","Характер оформления");
    const style=combo(themes,"auto",()=>{});
    style.id="style";
    label.append(style);
    const design=toggle("design","Поручить ИИ создать композицию каждого слайда",true);
    design.id="designRow";design.hidden=true;
    const search=toggle("pictures","Подобрать бесплатные фото в интернете",false);
    const keywords=tag("label","","Ключевые слова для фото · по желанию");
    keywords.id="photoQuery";keywords.hidden=true;
    const q=tag("input");q.id="keywords";q.maxLength=70;q.placeholder="Например, students laptop";
    keywords.append(q);
    const note=tag("div","small muted","Для поиска Openverse получит короткие ключевые слова. Проверьте фото и условия лицензии перед показом.");
    panel.append(tag("h2","","Оформление"),label,design,search,keywords,note);
    $("brief").querySelector("aside").insertBefore(panel,$("brief").querySelector(".guide"));
    $("pictures").onchange=()=>{keywords.hidden=!$("pictures").checked;};
  },
  engine(cloud,campus) {
    if (!$("designRow"))return;
    if ($("designRow").hidden===cloud || this.campus!==campus) {
      this.campus=campus;
      $("pictures").defaultChecked=cloud&&!campus;
      $("pictures").checked=cloud&&!campus;
      $("photoQuery").hidden=!$("pictures").checked;
    }
    $("designRow").hidden=!cloud;
  },
  options() {
    return {style:$("style").value, pictures:$("pictures").checked,keywords:$("pictures").checked?$("keywords").value:"",
      design:$("engine").value!=="local"&&$("design").checked};
  },
  appearance(data) {
    const panel=tag("div","card stack"),label=tag("label","","Базовая тема");
    const all=combo(themes,data.result.theme,v=>{
      data.result.theme=v;
      data.result.items.forEach((s,i)=>{s.custom=false;if($("custom"+i))$("custom"+i).checked=false;});
      changed();
      document.querySelectorAll(".rerender").forEach(el=>el.dispatchEvent(new Event("refresh")));
    });
    label.append(all);
    const count=Object.keys(data.art||{}).length;
    panel.append(label,tag("div","small muted","Фото в работе · "+count+". Смена темы включает базовое оформление. Индивидуальную композицию можно вернуть на каждом слайде."));
    if(data.options.pictures&&!count)panel.append(tag("div","small danger","Поиск не нашёл доступных фото. Подберите вручную под нужным слайдом."));
    return panel;
  },
  edit(card, item, index) {
    const design=active.designs?.[index], photo=active.art?.[index];
    item.custom ??= true;
    const preview=tag("div","rerender");
    function render() {
      const shown=photo && item.show_photo;
      preview.replaceChildren();
      if(item.custom && design && Boolean(shown)===design.elements.some(e=>e[0]==="photo")) {
        preview.append(seeDesign(design,item,photo));
      }else{
        const base=tag("div","preview theme-"+active.result.theme);
        base.append(tag("div","tag",formats[item.layout]),tag("h2","",item.heading));
        for(const text of item.points)base.append(tag("div","",text));
        if(shown) {
          const img=tag("img","thumbnail");
          img.alt=photo.title;img.src="data:image/jpeg;base64,"+photo.image;
          base.append(img);
        }
        preview.append(base);
      }
    }
    preview.addEventListener("refresh",render);
    render();
    card.append(preview);
    if(design) {
      const t=toggle("custom"+index,"Композиция дизайнера",item.custom);
      t.firstChild.onchange=e=>{item.custom=e.target.checked;changed();render();};
      card.append(t);
    }
    const label=tag("label","","Базовый макет");
    label.append(combo(formats,item.layout,v=>{
      item.layout=v;item.custom=false;
      if($("custom"+index))$("custom"+index).checked=false;
      changed();render();
    }));
    card.append(label,field("Заголовок",item,"heading",68,0,render));
    item.points.forEach((_,i)=>card.append(field("Тезис "+(i+1),item.points,i,105,0,render)));
    card.append(field("Заметки докладчика",item,"notes",1300,4));
    const details=tag("details"), controls=tag("div","stack");
    details.append(tag("summary","",photo?"Фото · "+photo.creator+" · "+photo.license:"Добавить фотографию"),controls);
    if(photo){
      const link=tag("a","link",photo.title+" · Источник");
      link.href=photo.url;link.target="_blank";link.rel="noopener noreferrer";
      const use=toggle("show"+index,"Включить фото в презентацию",item.show_photo);
      use.firstChild.onchange=e=>{item.show_photo=e.target.checked;changed();render();};
      controls.append(link,use);
    }
    const q=tag("input");q.value=photo?.query||item.image_query;q.maxLength=70;q.placeholder="Ключевые слова для поиска";
    q.setAttribute("aria-label","Запрос к Openverse");
    controls.append(q,tag("small","","В Openverse отправятся только эти ключевые слова."),
      btn(photo?"Найти другое фото":"Найти фото",async()=>{
        if(dirty)throw new Error("Сначала сохраните правки.");
        const data=await request("work/"+active.id+"/image/"+index,"POST",{query:q.value,consent:true,revision:active.revision});
        editor(data);
        document.querySelectorAll("article")[index].scrollIntoView();
        message("Фотография добавлена в файл.");
      },"soft"));
    card.append(details);
  }
};
