"""Сайт Duplio из одного шаблона: русский, английский и политика. Запуск: python site/build.py → site/out.

Картинки — site/img (рисует scenes.py, окно и сжатие снимает shots.py). Сторонних шрифтов, счётчиков и скриптов нет нарочно:
сайт никому не рассказывает, кто его открыл. Кнопка «Скачать» ведёт сразу на файл.
"""

import html
import json
import os
import re
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8")
HERE = os.path.dirname(os.path.abspath(__file__))
OUT, IMG = os.path.join(HERE, "out"), os.path.join(HERE, "img")
VERSION = "1.5.0"                # что отдаёт кнопка «Скачать»: сменить при выпуске
REPORT = os.environ.get("DUPLIO_REPORT", "")      # куда форма отправляет сообщение; пусто — форма видна, но говорит, что отправка не включена: так не публиковать
FILE = f"https://github.com/stimgaklike/Duplio/releases/download/v{VERSION}/Duplio-Setup-{VERSION}.exe"

T = {
    "ru": dict(
        title="Duplio — удали лишние копии", desc="Duplio находит одинаковые фото, видео и файлы и освобождает место. Бесплатно, для Windows.",
        other="EN", other_name="English", other_href="en/", h1="Удали копии. Верни место.", lead="Duplio найдёт одинаковые фото, видео и файлы.",
        get="Скачать", under="Бесплатно для Windows 10 и 11", got="Скачивается. Windows может предупредить: у Duplio пока нет платной подписи.",
        send="Отправить ссылку себе", send_under="Duplio ставится на компьютер", copied="Ссылка скопирована",
        app="Одна остаётся. Остальные — в Корзину.", app_alt="Окно Duplio: найдены одинаковые фото, одно отмечено «Останется», другие «В Корзину»",
        small="Найди разницу", small_p="Справа файл в {k} раза меньше.", slide="Сдвинь, чтобы сравнить до и после сжатия", mb="{x} МБ", kb="{x} КБ",
        meta="Фото знает о тебе лишнее", meta_p="Сотри это. Картинка не изменится.", tags=["Дом, улица, город", "31 декабря, 23:58", "Номер камеры", "Твоё имя"], clean="Стереть", back_="Вернуть",
        phone="С телефона — по воздуху", phone_p="Без провода и облака. Зашифровано.", play="Скоро в Google Play",
        conv="Откроется везде", pairs=[("HEIC", "JPEG"), ("MOV", "MP4"), ("AVI", "MP4"), ("Видео", "MP3")],
        words=["Бесплатно", "Без рекламы", "Без регистрации", "Без слежки"], bug="Что-то не так?", bug_p="Расскажи — починим.", ask="Что случилось?", mail="Почта, если нужен ответ", go="Отправить", going="Отправляю…", empty="Напиши пару слов.", thanks="Спасибо! Номер сообщения: ", fail="Не отправилось. Попробуй позже.", off="Отправка ещё не включена.",
        log="Есть журнал? Добавь его галочкой в самом Duplio: «Настройки» → «Сообщить о проблеме».", last="Сколько места вернёшь ты?", policy="Конфиденциальность",
        marks="Windows, Android и Google Play — товарные знаки их владельцев.", home="На главную", draft="Черновик: имя, почта и дата ещё не вписаны.", again="Нарисовать логотип ещё раз"),
    "en": dict(
        title="Duplio — delete extra copies", desc="Duplio finds duplicate photos, videos and files and frees up space. Free, for Windows.",
        other="RU", other_name="Русский", other_href="../", h1="Delete copies. Get space back.", lead="Duplio finds duplicate photos, videos and files.",
        get="Download", under="Free for Windows 10 and 11", got="Downloading. Windows may show a warning: Duplio has no paid certificate yet.",
        send="Send yourself the link", send_under="Duplio runs on your computer", copied="Link copied",
        app="One stays. The rest go to the bin.", app_alt="Duplio window: identical photos found, one marked Keep, the others marked for the Recycle Bin",
        small="Spot the difference", small_p="The right file is {k} times smaller.", slide="Drag to compare before and after compression", mb="{x} MB", kb="{x} KB",
        meta="Your photo says too much", meta_p="Erase it. The picture won't change.", tags=["Home, street, city", "December 31, 23:58", "Camera number", "Your name"], clean="Erase", back_="Undo",
        phone="From your phone, over the air", phone_p="No cable, no cloud. Encrypted.", play="Coming to Google Play",
        conv="Opens anywhere", pairs=[("HEIC", "JPEG"), ("MOV", "MP4"), ("AVI", "MP4"), ("Video", "MP3")],
        words=["Free", "No ads", "No account", "No tracking"], bug="Something wrong?", bug_p="Tell us and we'll fix it.", ask="What happened?", mail="Email, if you want a reply", go="Send", going="Sending…", empty="Write a few words.", thanks="Thank you! Message number: ", fail="Not sent. Try again later.", off="Sending isn't turned on yet.",
        log="Have a log? Tick the box in Duplio itself: Settings → Report a problem.", last="How much space will you get back?", policy="Privacy",
        marks="Windows, Android and Google Play are trademarks of their owners.", home="Home", draft="Draft: the name, email and date are not filled in yet.", again="Draw the logo again"),
}

CSS = """
:root{color-scheme:dark;--bg:#0a0d12;--ink:#f4f7fa;--dim:#a9b4c0;--blue:#1677ff;--green:#16d68a;--card:#141a22;--line:#29323d}
*{box-sizing:border-box;min-width:0}html{scroll-behavior:smooth;background:var(--bg)}
body{margin:0;color:var(--ink);font:18px/1.5 "Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;overflow-x:clip;-webkit-font-smoothing:antialiased}
h1,h2{font-family:"Segoe UI Variable Display","Segoe UI",system-ui,-apple-system,Roboto,sans-serif;font-weight:700;letter-spacing:-.03em;line-height:1.04;margin:0;text-wrap:balance}
h1{font-size:clamp(44px,7.4vw,104px)}h2{font-size:clamp(36px,5.6vw,76px)}p{margin:0;color:var(--dim);font-size:clamp(18px,1.9vw,24px);line-height:1.4;text-wrap:balance}
img{display:block;max-width:100%;height:auto}a{color:inherit}button{font:inherit;color:inherit}:focus-visible{outline:3px solid #ffc14d;outline-offset:4px}
.in{width:min(1240px,100%);margin:auto;padding-inline:max(20px,env(safe-area-inset-left))}section{padding-block:clamp(72px,12vw,168px);position:relative}
.mid{display:grid;grid-template-columns:minmax(0,1fr);justify-items:center;text-align:center;gap:18px}
.btn{display:inline-flex;align-items:center;justify-content:center;gap:12px;min-height:60px;padding:0 34px;border:0;border-radius:30px;background:linear-gradient(100deg,var(--blue),var(--green));color:#03120c;font-weight:700;font-size:20px;text-decoration:none;cursor:pointer;transition:transform .18s,box-shadow .18s;box-shadow:0 10px 40px #12a07a55}
.btn:hover{transform:translateY(-2px);box-shadow:0 16px 54px #12a07a88}.btn:active{transform:scale(.97)}.btn svg{width:22px;flex:none}.under{font-size:16px}.tip{font-size:16px;color:#ffd58a;min-height:1.5em}
.logo{display:inline-flex;align-items:center;gap:12px;border:0;background:none;padding:8px 8px 8px 0;cursor:pointer;font-weight:700;font-size:23px;letter-spacing:-.02em}.logo svg{width:46px;height:46px}
.mk{overflow:visible}.mk .l{stroke-dasharray:1 3;stroke-dashoffset:0}.mk .p{opacity:0}.mk .f{opacity:1}
.go .l{animation:draw .9s both}.go .l1{animation-duration:calc(var(--t)*.19);animation-timing-function:cubic-bezier(.6,0,1,1)}.go .l2{animation-duration:calc(var(--t)*.58);animation-delay:calc(var(--t)*.19);animation-timing-function:linear}.go .l3{animation-duration:calc(var(--t)*.23);animation-delay:calc(var(--t)*.77);animation-timing-function:cubic-bezier(0,0,.4,1)}
.go .p{animation:pale calc(var(--t)*1.06) both}.go .f{animation:full calc(var(--t)*1.06) both}.go .b{transform-origin:256px 256px;animation:breath .5s calc(var(--t)*.9) ease-in-out}
@keyframes draw{from{stroke-dashoffset:1.14}to{stroke-dashoffset:0}}@keyframes pale{0%,94%{opacity:.16}100%{opacity:0}}@keyframes full{0%,94%{opacity:0}100%{opacity:1}}@keyframes breath{50%{transform:scale(1.1)}}
.hero{position:relative;min-height:min(100svh,1000px);padding:0;display:grid;grid-template-rows:auto 1fr;overflow:clip;isolation:isolate}
header{display:flex;justify-content:space-between;align-items:center;padding-block:18px;z-index:2}.lang{display:grid;place-items:center;width:48px;height:48px;border-radius:50%;text-decoration:none;font-weight:700;font-size:16px;background:#ffffff14;backdrop-filter:blur(8px)}.lang:hover{background:#ffffff2b}
.say{align-self:center;display:grid;gap:22px;justify-items:start;padding-block:20px 72px;width:min(1240px,100%);margin-inline:auto;padding-inline:20px;z-index:2}.say h1{max-width:8.6em}.say p{color:#d3dbe4}.say .under{color:#b9c4cf}
.wall{position:absolute;z-index:-1;inset:-12% -6% -12% 42%;display:flex;gap:16px;transform:rotate(-9deg)}.wall::after{content:"";position:absolute;inset:0}.col{flex:1;display:grid;align-content:start;animation:up 70s linear infinite}.col:nth-child(even){animation-direction:reverse;animation-duration:84s}
.t{position:relative;padding-bottom:16px}.t img{width:100%;aspect-ratio:3/2;object-fit:cover;border-radius:14px}@keyframes up{to{transform:translateY(-50%)}}
.t i{position:absolute;inset:0 0 16px;border-radius:14px;box-shadow:inset 0 0 0 5px var(--green);opacity:0}.t i::after{content:"";position:absolute;right:16px;top:16px;width:34px;height:34px;border-radius:50%;background:var(--green) url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23032014' stroke-width='3.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m6 12.5 4 4 8-9'/%3E%3C/svg%3E") center/22px no-repeat}
.keep i{animation:keep 9s var(--d) infinite both}.copy img{animation:gone 9s var(--d) infinite both}@keyframes keep{0%,12%,92%,100%{opacity:0}20%,82%{opacity:1}}@keyframes gone{0%,22%{opacity:1;transform:none;filter:none}32%{opacity:.75;filter:grayscale(1);transform:scale(.96)}42%,86%{opacity:0;filter:grayscale(1);transform:scale(.3) rotate(14deg)}97%,100%{opacity:1;transform:none;filter:none}}
.shade{position:absolute;inset:0;z-index:-1;background:linear-gradient(90deg,var(--bg) 34%,#0a0d12e6 46%,#0a0d1200 74%),linear-gradient(0deg,var(--bg),#0a0d1200 22%)}
.win{margin-top:clamp(20px,4vw,56px);width:100%;border-radius:18px;box-shadow:0 0 0 1px #ffffff1f,0 50px 120px #000,0 0 160px #1677ff33,0 0 200px #16d68a26}
.cmp{position:relative;width:100%;aspect-ratio:16/10;border-radius:22px;overflow:hidden;margin-top:24px;--x:50%;touch-action:pan-y}.cmp img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}.cmp .a{clip-path:inset(0 0 0 var(--x))}
.cmp input{position:absolute;inset:0;width:100%;height:100%;opacity:0;cursor:ew-resize;margin:0}.cmp .bar{position:absolute;inset-block:0;left:var(--x);width:4px;margin-left:-2px;background:#fff;pointer-events:none}.cmp .bar::after{content:"";position:absolute;top:50%;left:50%;width:58px;height:58px;margin:-29px;border-radius:50%;background:#fff url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%230a0d12' stroke-width='2.4' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='m8 7-5 5 5 5M16 7l5 5-5 5'/%3E%3C/svg%3E") center/30px no-repeat;box-shadow:0 6px 24px #0008}
.cmp input:focus-visible~.bar::after{outline:3px solid #ffc14d;outline-offset:3px}.cmp b{position:absolute;bottom:18px;padding:8px 18px;border-radius:22px;background:#0a0d12d9;font-size:clamp(18px,2.2vw,26px);pointer-events:none}.cmp .l{left:18px}.cmp .r{right:18px;background:var(--green);color:#03120c}
.two{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.15fr);gap:clamp(32px,6vw,96px);align-items:center}.two .w{display:grid;gap:18px;justify-items:start}
.spy{position:relative;padding-block:26px}.spy img{width:100%;aspect-ratio:4/3;object-fit:cover;border-radius:22px}.spy span{position:absolute;padding:12px 20px;border-radius:26px;background:#fff;color:#0a0d12;font-weight:600;font-size:clamp(16px,1.6vw,20px);box-shadow:0 12px 34px #0009;transition:transform .6s cubic-bezier(.6,-.3,.7,.3),opacity .5s;transition-delay:calc(var(--i)*70ms);white-space:nowrap}
.spy span:nth-of-type(1){left:-8px;top:10%}.spy span:nth-of-type(2){right:-8px;top:32%}.spy span:nth-of-type(3){left:5%;bottom:24%}.spy span:nth-of-type(4){right:8%;bottom:4%}.off span{opacity:0;transform:translateY(70px) rotate(calc((var(--i) - 1.5)*16deg)) scale(.5);visibility:hidden;transition:transform .6s cubic-bezier(.6,-.3,.7,.3),opacity .5s,visibility 0s .9s;transition-delay:calc(var(--i)*70ms)}
.plain{background:#fff;color:#0a0d12;box-shadow:none}.plain:hover{box-shadow:0 12px 40px #fff3}
.air{position:relative;width:min(1000px,100%);aspect-ratio:1000/470;margin-top:30px}.ph,.pc{position:absolute;bottom:0;background:#05070a;box-shadow:0 0 0 2px #3a4553,0 30px 80px #000}.ph{left:4%;width:19%;aspect-ratio:9/18.5;border-radius:12% / 6%;padding:1.1%}.pc{right:2%;width:57%;aspect-ratio:16/10;border-radius:14px 14px 0 0;padding:1.2%}.pc::after{content:"";position:absolute;left:-8%;right:-8%;bottom:-5%;height:5%;background:linear-gradient(#55616f,#2a323c);border-radius:0 0 16px 16px}
.g{display:grid;gap:3%;height:100%;align-content:start;overflow:hidden;border-radius:6px}.ph .g{grid-template-columns:repeat(2,minmax(0,1fr));border-radius:9% / 4%}.pc .g{grid-template-columns:repeat(3,minmax(0,1fr));gap:2.5% 2%;padding:2%}.g img{width:100%;aspect-ratio:1;object-fit:cover;border-radius:5px}.pc .g img{aspect-ratio:16/9.6}
.pc .g img:nth-child(n+6){animation:land 6s calc(var(--n)*1.2s) infinite both}@keyframes land{0%,24%{opacity:0;transform:scale(.6)}32%,92%{opacity:1;transform:none}100%{opacity:0;transform:none}}
.fly{position:absolute;left:12%;bottom:58%;width:11%;aspect-ratio:3/2;object-fit:cover;border-radius:8px;box-shadow:0 10px 30px #000a;animation:fly 6s calc(var(--n)*1.2s) infinite both}@keyframes fly{0%,4%{opacity:0;transform:translate(0,0) scale(.7)}8%{opacity:1}16%{transform:translate(190%,-95%) rotate(8deg)}26%{opacity:1;transform:translate(390%,10%) rotate(0) scale(.9)}29%,100%{opacity:0;transform:translate(400%,30%) scale(.6)}}
.soon{display:inline-block;padding:10px 22px;border-radius:24px;border:1px solid #ffffff40;color:var(--ink);font-size:17px;margin-top:34px}
.ps{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:16px;width:100%;margin-top:30px}.pr{display:grid;place-items:center;aspect-ratio:1;border-radius:24px;background:var(--card);font:700 clamp(26px,3.4vw,46px)/1 "Segoe UI Variable Display","Segoe UI",system-ui,sans-serif;letter-spacing:-.03em;position:relative;overflow:hidden}.pr>*{grid-area:1/1}.pr s{text-decoration:none;color:#7f8b98;animation:out 5s calc(var(--n)*.35s) infinite both}.pr em{font-style:normal;animation:inn 5s calc(var(--n)*.35s) infinite both}.pr::before{content:"";position:absolute;inset:0;background:linear-gradient(140deg,var(--blue),var(--green));animation:fill 5s calc(var(--n)*.35s) infinite both}.pr em,.pr s{position:relative}
@keyframes out{0%,30%,100%{transform:none;opacity:1}40%,90%{transform:translateY(-120%);opacity:0}}@keyframes inn{0%,30%,100%{transform:translateY(120%);opacity:0}42%,90%{transform:none;opacity:1;color:#03120c}}@keyframes fill{0%,30%,100%{transform:translateY(101%)}42%,90%{transform:none}}
.ws{display:flex;flex-wrap:wrap;justify-content:center;gap:0 .5em;font-size:clamp(34px,5.4vw,74px);font-weight:700;letter-spacing:-.03em;line-height:1.2;list-style:none;margin:0;padding:0}.ws li:nth-child(1){color:#58a0ff}.ws li:nth-child(3){color:var(--green)}
.end{padding-top:20px}.end .btn{margin-top:14px}.end .mk{width:clamp(150px,20vw,250px);height:auto;cursor:pointer}.bigmark{border:0;background:none;padding:0;cursor:pointer;border-radius:30px}
form{display:grid;grid-template-columns:minmax(0,1fr);gap:14px;width:min(620px,100%);margin-top:18px;text-align:left}textarea,input[type=email]{width:100%;font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line);border-radius:18px;padding:16px 20px;min-height:58px}textarea{min-height:150px;resize:vertical;display:block}::placeholder{color:#8d99a6;opacity:1}textarea:focus-visible,input[type=email]:focus-visible{outline:3px solid var(--blue);outline-offset:0;border-color:transparent}form .btn{justify-self:start}.btn:disabled{opacity:.6;cursor:default;transform:none}form output{font-size:17px;min-height:1.5em;color:#ffd58a}form output.ok{color:var(--green);font-weight:700}form small{color:var(--dim);font-size:15px}
footer{border-top:1px solid var(--line);color:var(--dim);font-size:15px}footer .in{display:flex;flex-wrap:wrap;gap:4px 28px;align-items:center;padding-block:20px 28px}footer a{padding-block:10px;color:var(--ink);text-underline-offset:4px}footer p{font-size:15px}
.in2{opacity:0;transform:translateY(36px)}.in2.on{opacity:1;transform:none;transition:opacity .7s,transform .8s cubic-bezier(.2,.7,.2,1)}
.doc{max-width:760px;margin:auto;padding:28px 20px 80px;display:grid;grid-template-columns:minmax(0,1fr);gap:16px}.doc h1{font-size:clamp(25px,6.6vw,44px);line-height:1.12;letter-spacing:-.02em}.doc h2{font-size:26px;margin-top:20px;letter-spacing:-.01em}.doc p,.doc li{color:#d5dde5;font-size:17px;line-height:1.55;text-wrap:wrap}.doc ul{margin:0;padding-left:22px;display:grid;gap:8px}.doc .draft{background:#ffd98a;color:#2e2100;padding:12px 16px;border-radius:10px}.doc>a{justify-self:start;padding-block:10px}
@media(max-width:820px){.hero{min-height:100svh;grid-template-rows:auto 1fr auto}.wall{inset:-6% -14% 40% -14%;gap:10px}.t{padding-bottom:10px}.t i{inset:0 0 10px}.shade{background:linear-gradient(0deg,var(--bg) 40%,#0a0d12d9 52%,#0a0d1200 74%),linear-gradient(180deg,#0a0d12cc,#0a0d1200 16%)}.say{align-self:end;grid-row:2/4;padding-block:40vh 44px;gap:16px}.two{grid-template-columns:minmax(0,1fr)}.two .w{order:-1}.ps{grid-template-columns:repeat(2,minmax(0,1fr));gap:12px}.btn{width:100%}.two .btn{width:auto}.spy span{white-space:normal}.cmp{aspect-ratio:4/5}.ws{display:grid;justify-items:center}.air{aspect-ratio:1000/620}.ph{width:25%;left:1%}.pc{width:62%;right:6%}.win{border-radius:10px;width:185%;max-width:none;justify-self:start}.appw{overflow:hidden;padding-bottom:40px}}
@media(prefers-reduced-motion:reduce){*,*::before,*::after{animation:none!important;transition:none!important}html{scroll-behavior:auto}.pr s{display:none}.pr em{color:#03120c}.fly{display:none}}
"""

JS = """{
const $=(q,r=document)=>[...r.querySelectorAll(q)],still=matchMedia('(prefers-reduced-motion:reduce)').matches;
const play=s=>{s.classList.remove('go');s.getBoundingClientRect();s.classList.add('go')};
$('[data-logo]').forEach(b=>{const s=b.querySelector('.mk');b.onclick=()=>play(s);b.onpointerenter=e=>{if(e.pointerType==='mouse')play(s)}});
const tip=$('.tip'),say=t=>tip.forEach(x=>x.textContent=t),phone=/Android|iPhone|iPad/i.test(navigator.userAgent)||(/Mac/.test(navigator.userAgent)&&navigator.maxTouchPoints>1);
$('.get').forEach(a=>{const d=a.dataset;if(phone){a.querySelector('span').textContent=d.send;a.querySelector('svg')?.remove();a.parentElement.querySelector('.under').textContent=d.sendUnder;a.onclick=async e=>{e.preventDefault();const url=location.origin+location.pathname;
try{if(navigator.share)await navigator.share({title:'Duplio',url});else{await navigator.clipboard.writeText(url);say(d.copied)}}catch{}}}else a.addEventListener('click',()=>say(d.got))});
$('.cmp').forEach(c=>{const i=c.querySelector('input'),set=()=>c.style.setProperty('--x',i.value+'%');i.oninput=set;set()});
$('[data-clean]').forEach(b=>{const p=b.closest('.two').querySelector('.spy');b.onclick=()=>{const off=p.classList.toggle('off');b.textContent=off?b.dataset.back:b.dataset.clean;b.setAttribute('aria-pressed',off)}});
if(!still&&'IntersectionObserver'in window){const io=new IntersectionObserver(l=>l.forEach(e=>{if(!e.isIntersecting)return;io.unobserve(e.target);e.target.classList.add('on');$('.mk',e.target).forEach(play);const c=e.target.matches('.cmp')&&e.target;if(c){const i=c.querySelector('input'),t0=performance.now();let hand=0;i.addEventListener('pointerdown',()=>hand=1,{once:true});i.addEventListener('keydown',()=>hand=1,{once:true});const f=t=>{const k=(t-t0-500)/1800;if(hand||k>1){if(!hand){i.value=50;i.oninput()}return}if(k>0){i.value=50+26*Math.sin(k*Math.PI*2);i.oninput()}requestAnimationFrame(f)};requestAnimationFrame(f)}}),{threshold:.15});
$('.rise').forEach(x=>{if(x.getBoundingClientRect().top>innerHeight)x.classList.add('in2');io.observe(x)})}
$('header .mk').forEach(play);
const f=$('form')[0];if(f){const d=f.dataset,o=f.querySelector('output'),b=f.querySelector('button'),t=f.querySelector('textarea'),say2=(x,ok)=>{o.textContent=x;o.className=ok?'ok':''};t.oninput=()=>say2('');
f.onsubmit=async e=>{e.preventDefault();if(!t.value.trim()){say2(d.empty);t.focus();return}if(!d.to){say2(d.off);return}
const id=[...crypto.getRandomValues(new Uint8Array(4))].map(x=>x.toString(16).padStart(2,'0')).join('').toUpperCase(),m=f.querySelector('input').value.trim(),all=[...f.elements],go=b.textContent;
all.forEach(x=>x.disabled=true);b.textContent=d.going;say2('');
try{const a=await fetch(d.to,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id,from:'site',about:{browser:navigator.userAgent,screen:screen.width+'×'+screen.height,language:document.documentElement.lang},text:t.value.trim().slice(0,5000),...(m&&{reply:m})})});if(!a.ok)throw 0;f.reset();say2(d.thanks+id,1)}catch{say2(d.fail)}
all.forEach(x=>x.disabled=false);b.textContent=go}}}"""

LINES = ("M236 242C196 196 160 160 118 160C70 160 52 200 40 262", "M62 232C60 262 58 290 60 312C68 362 120 372 165 350C230 315 270 240 330 205C380 176 447 190 450 250C452 290 452 300 452 312",
         "M452 312C446 346 425 385 345 385C345 385 284 325 284 325")       # те же линии пера, что в brand.py и Logo.java


def mark(n, up, time="1.3s"):
    """Знак, который рисуется одной линией: маска едет по настоящей картинке."""
    clips = (f' clip-path="url(#a{n})"', f' clip-path="url(#b{n})"', "")
    lines = "".join(f'<g{c}><path class="l l{k + 1}" pathLength="1" d="{d}"/></g>' for k, (d, c) in enumerate(zip(LINES, clips)))
    pic = f'<image href="{up}mark.png" width="512" height="512"'
    return (f'<svg class="mk" viewBox="0 0 512 512" style="--t:{time}" aria-hidden="true"><defs><clipPath id="a{n}"><path d="M-60-60H522L-60 522Z"/></clipPath><clipPath id="b{n}"><path clip-rule="evenodd" d="M-99-99H611V611H-99ZM347 255H400V520H82Z"/></clipPath>'
            f'<mask id="m{n}" maskUnits="userSpaceOnUse" x="-60" y="-60" width="632" height="632"><g fill="none" stroke="#fff" stroke-width="118" stroke-linecap="round" stroke-linejoin="round">{lines}</g></mask></defs>'
            f'<g class="b">{pic} class="p"/>{pic} mask="url(#m{n})"/>{pic} class="f"/></g></svg>')


def num(x, lang):
    s = f"{x:.1f}".rstrip("0").rstrip(".") if x < 10 else str(round(x))
    return s.replace(".", ",") if lang == "ru" else s


def size(n, t, lang):
    return t["mb"].format(x=num(n / 2 ** 20, lang)) if n >= 2e6 else t["kb"].format(x=round(n / 1024))      # меньше 2 МБ — в КБ: «1 МБ» не сошёлся бы с «в 2,5 раза»


def page(lang, title, desc, body, up, script=""):
    return f"""<!doctype html>
<html lang="{lang}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><meta name="description" content="{desc}"><meta name="theme-color" content="#0a0d12"><link rel="icon" href="{up}mark.png"><link rel="stylesheet" href="{up}style.css"></head>
<body>{body}{script}</body></html>
"""


def main_page(lang):
    t = {k: html.escape(v).replace(" — ", "\u00a0— ") if isinstance(v, str) else v for k, v in T[lang].items()}      # тире не начинает строку
    up = "" if lang == "ru" else "../"
    pic = lambda n, cls="", st="", lazy=True: f'<img src="{up}img/{n}.webp" alt="" width="720" height="480"{" loading=lazy" if lazy else ""}{f" class={cls}" if cls else ""}{f" style={st}" if st else ""}>'     # noqa: E731
    with open(os.path.join(IMG, "sizes.json")) as f:
        was, now = json.load(f)
    cols = (("aurora", "aurora!", "dunes", "city"), ("peak", "sea", "sea!", "forest"), ("field", "lake", "lake!", "night"))
    wall = ""
    for c, names in enumerate(cols):
        one = "".join(f'<div class="t{" copy" if n.endswith("!") else " keep" if n + "!" in names else ""}" style="--d:{-3 * c + 1}s">{pic(n.rstrip("!"), lazy=False)}<i></i></div>' for n in names)
        wall += f'<div class="col">{one * 2}</div>'
    down = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 4v12M6.5 11 12 16.5 17.5 11M5 20.5h14"/></svg>'
    get = f'<a class="btn get" href="{FILE}" data-got="{t["got"]}" data-send="{t["send"]}" data-send-under="{t["send_under"]}" data-copied="{t["copied"]}">{down}<span>{t["get"]}</span></a><p class="under">{t["under"]}</p><p class="tip" aria-live="polite"></p>'
    small = ("lake", "aurora", "peak", "dunes", "sea", "field", "forest", "city", "night", "lake", "peak", "sea")
    gal = lambda k, first=99: "".join(pic(n, st=f"--n:{i - first}" if i >= first else "") for i, n in enumerate(small[:k]))      # noqa: E731
    fly = "".join(pic(n, "fly", f"--n:{i}") for i, n in enumerate(("field", "forest", "city", "night")))
    body = f"""<div class="hero"><header class="in"><button class="logo" data-logo aria-label="{t['again']}">{mark(1, up)}Duplio</button><a class="lang" href="{t['other_href']}" hreflang="{'en' if lang == 'ru' else 'ru'}" aria-label="{t['other_name']}">{t['other']}</a></header>
<div class="say"><h1>{t['h1']}</h1><p>{t['lead']}</p>{get}</div><div class="wall" aria-hidden="true">{wall}</div><div class="shade"></div></div>
<main><section class="appw"><div class="in mid"><h2 class="rise">{t['app']}</h2><img class="win rise" src="{up}img/app-{lang}.webp" width="2220" height="1388" loading="lazy" alt="{t['app_alt']}"></div></section>
<section><div class="in mid"><h2 class="rise">{t['small']}</h2><p class="rise">{t['small_p'].replace('{k}', num(was / now, lang))}</p>
<div class="cmp rise"><img src="{up}img/before.webp" alt="" loading="lazy"><img class="a" src="{up}img/after.webp" alt="" loading="lazy"><input type="range" id="slide" min="0" max="100" value="50" aria-label="{t['slide']}"><span class="bar"></span><b class="l">{size(was, t, lang)}</b><b class="r">{size(now, t, lang)}</b></div></div></section>
<section><div class="in two"><div class="w rise"><h2>{t['meta']}</h2><p>{t['meta_p']}</p><button class="btn plain" id="clean" data-clean="{t['clean']}" data-back="{t['back_']}" aria-pressed="false">{t['clean']}</button></div>
<div class="spy rise">{pic('lake')}{''.join(f'<span style="--i:{i}">{html.escape(x)}</span>' for i, x in enumerate(t['tags']))}</div></div></section>
<section><div class="in mid"><h2 class="rise">{t['phone']}</h2><p class="rise">{t['phone_p']}</p><div class="air" aria-hidden="true"><div class="ph"><div class="g">{gal(8)}</div></div><div class="pc"><div class="g">{gal(9, 5)}</div></div>{fly}</div><span class="soon">{t['play']}</span></div></section>
<section><div class="in mid"><h2 class="rise">{t['conv']}</h2><div class="ps">{''.join(f'<div class="pr" style="--n:{i}"><s>{a}</s><em>{b}</em></div>' for i, (a, b) in enumerate(t['pairs']))}</div></div></section>
<section><ul class="in ws rise">{''.join(f'<li>{w}</li>' for w in t['words'])}</ul></section>
<section><div class="in mid"><h2 class="rise">{t['bug']}</h2><p class="rise">{t['bug_p']}</p><form novalidate data-to="{html.escape(REPORT)}" data-empty="{t['empty']}" data-off="{t['off']}" data-going="{t['going']}" data-thanks="{t['thanks']}" data-fail="{t['fail']}">
<textarea id="what" maxlength="5000" placeholder="{t['ask']}" aria-label="{t['ask']}"></textarea><input id="mail" type="email" maxlength="200" autocomplete="email" placeholder="{t['mail']}" aria-label="{t['mail']}"><button class="btn">{t['go']}</button><output aria-live="polite"></output><small>{t['log']}</small></form></div></section>
<section class="end"><div class="in mid rise"><button class="bigmark" data-logo aria-label="{t['again']}">{mark(2, up, '1.9s')}</button><h2>{t['last']}</h2>{get}</div></section></main>
<footer><div class="in"><a href="privacy.html">{t['policy']}</a><p>{t['marks']}</p></div></footer>"""
    return page(lang, t["title"], t["desc"], body, up, f'<script src="{up}site.js"></script>')


def policy(lang):
    t, up = T[lang], "" if lang == "ru" else "../"
    with open(os.path.join(HERE, f"privacy.{lang}.md"), encoding="utf-8") as f:
        text = f.read()
    out, ul = [], False
    for line in html.escape(text, quote=False).split("\n"):
        line = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", line.rstrip())
        if line.startswith("- "):
            out.append(("" if ul else "<ul>") + f"<li>{line[2:]}</li>")
            ul = True
            continue
        if ul and line:
            out.append("</ul>")
            ul = False
        m = re.match(r"(#+) (.+)", line)
        if m:
            out.append(f"<h{len(m[1])}>{m[2]}</h{len(m[1])}>")
        elif line:
            out.append(f"<p>{line}</p>")
    draft = f'<p class="draft">{t["draft"]}</p>' if "[" in text else ""
    return page(lang, t["policy"] + " — Duplio", t["policy"], f'<div class="doc"><a href="./">{t["home"]}</a>{draft}{"".join(out)}{"</ul>" if ul else ""}</div>', up)


def main():
    shutil.rmtree(OUT, ignore_errors=True)
    os.makedirs(os.path.join(OUT, "en"))
    shutil.copytree(IMG, os.path.join(OUT, "img"), ignore=shutil.ignore_patterns("*.json"))
    from PIL import Image
    Image.open(os.path.join(HERE, "..", "branding", "mark-512.png")).convert("RGBA").save(os.path.join(OUT, "mark.png"), optimize=True)
    files = {"style.css": CSS, "site.js": JS, "index.html": main_page("ru"), "en/index.html": main_page("en"), "privacy.html": policy("ru"), "en/privacy.html": policy("en")}
    for name, text in files.items():
        with open(os.path.join(OUT, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    if not REPORT:
        print("ВНИМАНИЕ: форма «Что-то не так?» никуда не отправляет (DUPLIO_REPORT) — публиковать рано")
    print("готово:", ", ".join(files), sum(os.path.getsize(os.path.join(d, f)) for d, _s, fs in os.walk(OUT) for f in fs) // 1024, "КБ")


if __name__ == "__main__":
    main()
