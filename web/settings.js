"use strict";
const presets={ollama:"http://127.0.0.1:11434/v1",studio:"http://127.0.0.1:1234/v1"};
let profile;
function feedback(text,err=false) {
  $("aiMessage").textContent=text;
  $("aiMessage").className=err?"small danger":"small";
}
function adjustSettings() {
  const mode=$("aiEngine").value, campus=mode==="campus", offline=mode==="local";
  const enabled=profile.engines.includes(mode);
  $("campusHost").hidden=$("pickModel").hidden=$("campusHelp").hidden=!campus;
  $("orcaHelp").hidden=mode!=="orca";
  $("vultrHelp").hidden=mode!=="vultr";
  $("aiState").textContent=offline?"Без ИИ":enabled?"Подключено":"Не настроено";
  $("apiKey").value="";
  $("keyBox").hidden=offline;
  $("keyLabel").textContent=campus?"Ключ сервера · если требуется":"Ключ API";
  $("apiKey").placeholder=profile.keys[mode]?"Уже сохранён. Вставьте новый для замены":"Вставьте ключ";
  $("keyHelp").textContent="Ключ останется на сервере и больше не появится в браузере.";
  $("noKey").checked=false;
  $("resetLocal").hidden=!campus||!profile.keys.campus;
  $("forgetAI").hidden=!enabled;
  $("applyAI").textContent=offline?"Сохранить выбор":"Проверить и сохранить";
  $("connectionInfo").textContent=offline?"Локальная обработка по правилам не вызывает языковую модель. Подключения останутся сохранёнными.":campus?"Для проверки запрос уйдёт только на указанный сервер. При смене адреса прежний ключ не используется.":"Проверка использует один запрос к бесплатной версии DeepSeek 1214. Перехода на платную модель нет.";
  if(campus) {
    $("base").value=profile.base;
    $("edition").value=Object.keys(presets).find(k=>presets[k]===profile.base)||"other";
    $("model").value=profile.model;
  }
  if(!window.isSecureContext && !offline)feedback("Для ввода ключа нужен HTTPS или доступ через localhost на самом сервере.",true);
  else feedback("");
}
function draftProfile() {
  if (!window.isSecureContext && $("aiEngine").value!=="local") throw new Error("Откройте кабинет по HTTPS или через localhost.");
  const local=$("aiEngine").value==="campus";
  return {engine:$("aiEngine").value,base:local?$("base").value.trim():presets.ollama,model:local?$("model").value.trim():"",
      key:$("apiKey").value.trim(),clear_key:local&&$("noKey").checked};
}
async function settingsView() {
  if (!mayLeave())return;
  profile=await request("settings");
  view("aiPanel","settings");
  $("aiEngine").value=profile.default==="local"?"orca":profile.default;
  adjustSettings();
}
$("settings").onclick=protect(settingsView);
$("configureAI").onclick=protect(async()=>{
  const mode=$("engine").value;
  await settingsView();
  $("aiEngine").value=mode;
  adjustSettings();
});
$("aiEngine").onchange=adjustSettings;
$("edition").onchange=()=>{
  $("base").value=presets[$("edition").value]||"";
  $("model").value=$("apiKey").value="";
  $("installed").replaceChildren();
};
$("base").oninput=()=>{
  $("edition").value="other";
  $("apiKey").value="";
  $("installed").replaceChildren();
};
$("detect").onclick=protect(async()=>{
  feedback("Получаем список с сервера…");
  try{
    const list=await request("settings/models","POST",draftProfile());
    $("installed").replaceChildren();
    for(const m of list.models)$("installed").append(new Option(m,m));
    if(list.models.length && !list.models.includes($("model").value)) $("model").value=list.models[0];
    feedback(list.models.length?"Доступно моделей "+list.models.length+". Выберите нужную или введите её идентификатор.":"Нет загруженных моделей. Укажите идентификатор вручную.");
  }catch(e){feedback(e.message,true);}
});
$("aiForm").onsubmit=protect(async()=>{
  $("applyAI").disabled=true;
  feedback("Проверяем подключение…");
  try{
    const mode=$("aiEngine").value;
    profile=await request("settings","POST",draftProfile());
    $("apiKey").value="";
    await refresh();
    $("engine").value=profile.default;
    engineChanged();
    adjustSettings();
    feedback(mode==="local"?"Сохранено. Выбрана обработка по правилам.":"Соединение проверено. Модель выбрана по умолчанию.");
    message("Сохранено. Откройте вкладку «Подготовка».");
  }catch(e){feedback(e.message,true);}
  finally{$("applyAI").disabled=false;}
});
$("forgetAI").onclick=protect(async()=>{
  const mode=$("aiEngine").value;
  if (!confirm("Отключить подключение и удалить его ключ из настроек кабинета? Если ключ задан в .env, файл останется без изменений."))return;
  profile=await request("settings/"+mode,"DELETE");
  await refresh();
  $("engine").value=profile.default;
  engineChanged();adjustSettings();
  feedback("Подключение отключено. При необходимости отзовите ключ у поставщика.");
});
