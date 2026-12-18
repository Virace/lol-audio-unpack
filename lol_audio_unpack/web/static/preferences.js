import { api, toast } from './common.js';

// 只将发生变化的偏好发给本机程序。输出目录、游戏客户端由 setup 单独管理。
const defaults = {
  startup_source:'game', last_source:'game',
  ignore_revision:true, open_browser:false,
  hardlink:false, format:'wav', open_after_export:false, theme:'light', adaptive_color:true, dense:false,
  sample_format:'pcm16', group_type:true, group_event:false, separate:false, hide_base:true, recent:false,
  region:false, save_visible:false, save_preview:false, volume:0.2, muted:false, device:'', left:null, right:null, mode:'once', speed:1,
};
export const settings = {...defaults,output:'',library:''};
// 原始来源标签仍用于识别版本、收藏和重跑，只在显示时缩短数字版本。
export function versionLabel(label) {
  return settings.ignore_revision ? label?.replace(/(^| · )(\d+\.\d+)(?:\.\d+)+(?= · |$)/, '$1$2') : label;
}
let saved={...defaults};
let ready=false;
let queue=Promise.resolve();
export function loadSettings(values) {
  Object.assign(settings,defaults,values);
  saved={...defaults,...values};
  ready=true;
}
export function persist(patch={}) {
  Object.assign(settings,patch);
  if (!ready) return Promise.resolve();
  const changes = {};
  for (const key of Object.keys(defaults)) {
    if (settings[key]!==saved[key]) changes[key]=settings[key];
  }
  if (!Object.keys(changes).length) return queue;
  Object.assign(saved,changes);
  const request=queue.then(()=>api('profile-update',{settings:changes}));
  queue=request.catch(error=>{
    for (const key of Object.keys(changes)) if (saved[key]===changes[key]) delete saved[key];
    toast('本地设置未能保存 · '+error.message);
  });
  return request;
}
