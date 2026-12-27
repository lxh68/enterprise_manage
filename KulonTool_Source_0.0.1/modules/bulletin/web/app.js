/* Runtime-only Vue; all artwork is composed by the local Pillow renderer. */
(() => {
  const {ref, reactive, watch, nextTick, computed} = Vue;
  Vue.createApp({render:globalThis.KulonBulletinRender, setup(){
    const empty=()=>({template:'order-share',share:'',name:'',avatar:'',country:'',customer:'',amount:'',currency:'USD',crop:{zoom:1,x:0,y:0}});
    const form=reactive(empty());
    const templates=[{id:'order-share',name:'签单分享版',width:1834,height:3430}];
    const selectedTemplate=computed(()=>templates.find(t=>t.id===form.template));
    const symbols={USD:'$',CNY:'¥',EUR:'€',GBP:'£',JPY:'JP¥',HKD:'HK$',AUD:'A$',CAD:'C$',CHF:'CHF '};
    const currencies=Object.keys(symbols), poster=ref(''), status=ref(''), hasError=ref(false);
    const working=ref(false), saving=ref(false), canSave=ref(false), cropCanvas=ref(null), previewScale=ref(100);
    let source=null, drag=null, revision=0, previewRevision=0, timer=null, queued=false, uploadId=0;
    async function rpc(action,data){
      if(!globalThis.tkwry?.invoke)throw Error('内嵌连接尚未就绪，请稍后重试');
      for(let attempt=0;;attempt++){
        try{const reply=await globalThis.tkwry.invoke('bulletin_rpc',{payload:{action,data}});
          if(!reply?.ok)throw Error(reply?.error?.message || '操作未完成');
          return reply.result;
        }catch(error){if(action!=='render' || attempt>=2 || error?.name!=='RpcCancelledError'
          || error?.message!=='rpc cancelled by navigation')throw error;
          await new Promise(resolve=>setTimeout(resolve,150*(attempt+1)));}
      }
    }
    function message(value,error=false){status.value=value;hasError.value=error;}
    async function renderNow(){
      clearTimeout(timer);
      if(working.value){queued=true;return;}
      working.value=true;canSave.value=false;
      const current=revision;
      try{const result=await rpc('render',{form:JSON.parse(JSON.stringify(form)),revision:current});
        if(current===revision){poster.value=result.image;previewRevision=result.revision;canSave.value=true;message('预览已更新');}}
      catch(error){if(current===revision)message(error.message,true);}
      finally{working.value=false;if(queued || current!==revision){queued=false;renderNow();}}
    }
    function drawCrop(){
      const canvas=cropCanvas.value;if(!source||!canvas)return;
      const ctx=canvas.getContext('2d'), side=Math.min(source.width,source.height)/form.crop.zoom;
      const cx=source.width/2+form.crop.x*(source.width-side)/2;
      const cy=source.height/2+form.crop.y*(source.height-side)/2;
      ctx.clearRect(0,0,240,240);ctx.fillStyle='#fff4e6';ctx.fillRect(0,0,240,240);
      ctx.drawImage(source,cx-side/2,cy-side/2,side,side,0,0,240,240);
    }
    watch(form,()=>{revision++;canSave.value=false;clearTimeout(timer);timer=setTimeout(renderNow,90);nextTick(drawCrop);},{deep:true,flush:'sync'});
    function chooseAvatar(event){
      const file=event.target.files?.[0];event.target.value='';if(!file)return;
      const id=++uploadId;
      if(file.size>10_000_000){message('头像文件不能超过 10 MB',true);return;}
      if(!/\.(jpe?g|png)$/i.test(file.name) || file.type && !/^image\/(png|jpeg)$/i.test(file.type)){
        message('仅支持 JPG、JPEG、PNG 图片',true);return;}
      const reader=new FileReader();
      reader.onerror=()=>{if(id===uploadId)message('头像文件读取失败，请重新选择',true);};
      reader.onload=()=>{
        const image=new Image();
        image.onload=async()=>{
          if(id!==uploadId)return;
          if(image.width*image.height>30_000_000){message('头像不能超过 3000 万像素',true);return;}
          // Retain source aspect, cap pixel count and apply browser EXIF orientation.
          const scale=Math.min(1,1800/Math.max(image.width,image.height)), canvas=document.createElement('canvas');
          canvas.width=Math.max(1,Math.round(image.width*scale));canvas.height=Math.max(1,Math.round(image.height*scale));
          canvas.getContext('2d').drawImage(image,0,0,canvas.width,canvas.height);
          const normalized=canvas.toDataURL('image/png');
          const normalizedImage=new Image();
          normalizedImage.onload=async()=>{if(id!==uploadId)return;source=normalizedImage;form.crop={zoom:1,x:0,y:0};form.avatar=normalized;await nextTick();drawCrop();};
          normalizedImage.src=normalized;
        };
        image.onerror=()=>{if(id===uploadId)message('图片内容无法解析，请换一张 JPG 或 PNG 图片',true);};
        image.src=String(reader.result || '');
      };
      reader.readAsDataURL(file);
    }
    function cropDown(event){drag={x:event.clientX,y:event.clientY};event.target.setPointerCapture(event.pointerId);}
    function cropMove(event){
      if(!drag||!source)return;
      const side=Math.min(source.width,source.height)/form.crop.zoom;
      const factor=side/event.target.getBoundingClientRect().width;
      const dx=(event.clientX-drag.x)*factor,dy=(event.clientY-drag.y)*factor;
      if(source.width>side)form.crop.x=Math.max(-1,Math.min(1,form.crop.x-2*dx/(source.width-side)));
      if(source.height>side)form.crop.y=Math.max(-1,Math.min(1,form.crop.y-2*dy/(source.height-side)));
      drag={x:event.clientX,y:event.clientY};drawCrop();
    }
    function cropUp(){drag=null;}
    function centerAvatar(){form.crop={zoom:1,x:0,y:0};}
    function formatAmount(){
      const raw=form.amount.replaceAll(',','').trim();
      if(!/^\d+(\.\d{0,12})?$/.test(raw))return;
      const [whole,fraction]=raw.split('.');
      form.amount=whole.replace(/^0+(?=\d)/,'').replace(/\B(?=(\d{3})+(?!\d))/g,',')+(fraction===undefined?'':'.'+fraction);
    }
    function reset(){uploadId++;source=null;drag=null;Object.assign(form,empty());message('已重置');}
    async function save(){
      if(!canSave.value||working.value||saving.value)return;
      if(!form.name.trim()||!form.avatar||!form.country.trim()||!form.customer.trim()||!/[1-9]/.test(form.amount)){
        message('请填写姓名、头像、国家、客户及大于零的成交金额',true);return;}
      saving.value=true;
      try{const result=await rpc('save',{form:JSON.parse(JSON.stringify(form)),revision:previewRevision});
        if(result.cancelled){message('已取消保存');}
        else if(result.server_saved===false){message('高清 PNG 已保存：'+result.path+'（注意：喜报表单同步服务器失败'+(result.server_error?'：'+result.server_error:'')+'）',true);}
        else{message('高清 PNG 已保存并同步至服务器：'+result.path);}}
      catch(error){message(error.message,true);}finally{saving.value=false;}
    }
    nextTick(renderNow);
    return {form,templates,selectedTemplate,symbols,currencies,poster,status,hasError,working,saving,canSave,cropCanvas,previewScale,
      chooseAvatar,cropDown,cropMove,cropUp,centerAvatar,formatAmount,reset,save};
  }}).mount('#app');
})();
