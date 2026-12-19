import {api} from '../shared/api.js';

const card=document.querySelector('.auth-card');
const form=document.querySelector('#auth-form');
const otpForm=document.querySelector('#otp-form');
const otpInput=document.querySelector('#otp-code');
const otpTargetEmail=document.querySelector('#otp-target-email');
const otpMessage=document.querySelector('#otp-message');
const verifyOtpBtn=document.querySelector('#verify-otp-button');
const resendOtpBtn=document.querySelector('#resend-otp-button');
const backToAuthBtn=document.querySelector('#back-to-auth-button');
const qrSignInBtn=document.querySelector('#qr-signin-button');
const qrPanel=document.querySelector('#qr-panel');
const qrSvgFrame=document.querySelector('#qr-svg-frame');
const qrStatus=document.querySelector('#qr-status');
const refreshQrBtn=document.querySelector('#refresh-qr-button');
const closeQrBtn=document.querySelector('#close-qr-button');
const qrApprovePanel=document.querySelector('#qr-approve-panel');
const confirmQrBtn=document.querySelector('#confirm-qr-button');
const cancelQrApproveBtn=document.querySelector('#cancel-qr-approve-button');
const qrApproveMessage=document.querySelector('#qr-approve-message');
const nameField=document.querySelector('#name-field');
const nameInput=document.querySelector('#name');
const password=document.querySelector('#password');
const message=document.querySelector('#form-message');
const submit=document.querySelector('#submit-button');
let registering=false;
let pendingOtpState=null;
let resendTimer=null;
let qrPollTimer=null;
let qrCountdownTimer=null;
let activeQrSession=null;

const urlParams=new URLSearchParams(location.search);
const pendingQrSessionId=(urlParams.get('qr_session')||'').trim();
const pendingQrCode=(urlParams.get('qr_code')||'').trim();
const isQrApprovalMode=Boolean(pendingQrSessionId&&pendingQrCode);

function setNotice(text,success=false,target=message){target.textContent=text;target.classList.toggle('success',success)}
function startResendCooldown(seconds=30){
  clearInterval(resendTimer);
  let left=seconds;
  resendOtpBtn.disabled=true;
  resendOtpBtn.textContent=`Resend OTP (${left}s)`;
  resendTimer=setInterval(()=>{
    left-=1;
    if(left<=0){
      clearInterval(resendTimer);
      resendOtpBtn.disabled=false;
      resendOtpBtn.textContent='Resend OTP';
    }else{
      resendOtpBtn.textContent=`Resend OTP (${left}s)`;
    }
  },1000);
}
function enterOtpStep(purpose,email,notice){
  pendingOtpState={purpose,email};
  card.classList.add('is-otp');
  form.hidden=true;
  otpForm.hidden=false;
  otpTargetEmail.textContent=email;
  otpInput.value='';
  document.querySelector('#form-title').innerHTML=purpose==='REGISTER'?'Verify Your <span>Email</span>':'Verify <span>Sign-In OTP</span>';
  document.querySelector('#form-subtitle').textContent=purpose==='REGISTER'
    ?'Confirm your 6-digit email OTP before your VisionSort account is created.'
    :'Enter the 6-digit verification OTP sent to your registered email address.';
  setNotice(notice||'',true,otpMessage);
  startResendCooldown(30);
  otpInput.focus();
}
function exitOtpStep(){
  clearInterval(resendTimer);
  pendingOtpState=null;
  card.classList.remove('is-otp');
  otpForm.hidden=true;
  form.hidden=false;
  updateMode();
}
function stopQrTimers(){
  clearInterval(qrPollTimer);
  clearInterval(qrCountdownTimer);
  qrPollTimer=null;
  qrCountdownTimer=null;
}
function exitQrMode(){
  stopQrTimers();
  activeQrSession=null;
  card.classList.remove('is-qr');
  qrPanel.hidden=true;
  qrApprovePanel.hidden=true;
  form.hidden=false;
  updateMode();
}
async function finishAuth(accessToken,noticeTarget=message){
  localStorage.setItem('visionsort_token',accessToken);
  if(isQrApprovalMode){
    try{
      const res=await api('/api/auth/qr/approve',{method:'POST',body:{session_id:pendingQrSessionId,qr_code:pendingQrCode}});
      setNotice(res.message||'Desktop QR sign-in approved. Returning to your dashboard…',true,noticeTarget);
      history.replaceState({},'',location.pathname);
      setTimeout(()=>location.href='../dashboard/',900);
      return;
    }catch(error){
      setNotice(error.message||'Could not approve QR session; signing in locally…',false,noticeTarget);
    }
  }
  setNotice('Sign-in successful. Opening your dashboard…',true,noticeTarget);
  location.href='../dashboard/';
}
async function startQrSignIn(){
  stopQrTimers();
  card.classList.add('is-qr');
  form.hidden=true;
  otpForm.hidden=true;
  qrApprovePanel.hidden=true;
  qrPanel.hidden=false;
  document.querySelector('#form-title').innerHTML='QR Code <span>Sign In</span>';
  document.querySelector('#form-subtitle').textContent='Scan the QR code below using a signed-in device or your phone.';
  qrSvgFrame.textContent='Generating QR code…';
  setNotice('Waiting for scan…',true,qrStatus);
  try{
    const session=await api('/api/auth/qr/start',{method:'POST',auth:false});
    activeQrSession=session;
    qrSvgFrame.innerHTML=session.qr_svg;
    let remaining=Number(session.expires_in_seconds||180);
    setNotice(`Expires in ${remaining}s · Scan to sign in`,true,qrStatus);
    qrCountdownTimer=setInterval(()=>{
      remaining-=1;
      if(remaining<=0){
        stopQrTimers();
        setNotice('QR code expired. Click Refresh QR Code.',false,qrStatus);
      }else if(activeQrSession){
        setNotice(`Expires in ${remaining}s · Waiting for mobile approval…`,true,qrStatus);
      }
    },1000);
    qrPollTimer=setInterval(async()=>{
      if(!activeQrSession)return;
      try{
        const st=await api(`/api/auth/qr/status/${encodeURIComponent(activeQrSession.session_id)}?secret=${encodeURIComponent(activeQrSession.qr_code)}`,{auth:false});
        if(st.status==='approved'&&st.access_token){
          stopQrTimers();
          localStorage.setItem('visionsort_token',st.access_token);
          setNotice('QR sign-in approved! Opening your dashboard…',true,qrStatus);
          location.href='../dashboard/';
        }else if(st.status==='expired'||st.status==='consumed'){
          stopQrTimers();
          setNotice('QR code expired. Click Refresh QR Code.',false,qrStatus);
        }
      }catch(error){
        stopQrTimers();
        setNotice(error.message||'QR check failed.',false,qrStatus);
      }
    },2000);
  }catch(error){
    qrSvgFrame.textContent='QR unavailable';
    setNotice(error.message||'Could not generate QR sign-in code.',false,qrStatus);
  }
}
function enterQrApproveScreen(){
  card.classList.add('is-qr');
  form.hidden=true;
  otpForm.hidden=true;
  qrPanel.hidden=true;
  qrApprovePanel.hidden=false;
  document.querySelector('#form-title').innerHTML='Approve <span>QR Sign-In</span>';
  document.querySelector('#form-subtitle').textContent='Confirm on this signed-in device to open VisionSort on your computer.';
  setNotice('',true,qrApproveMessage);
}
function updateMode(){
  card.classList.toggle('is-register',registering);
  nameField.hidden=!registering;nameInput.required=registering;
  document.querySelector('#form-title').innerHTML=registering?'Create an Account':'Sign In to <span>VisionSort</span>';
  document.querySelector('#form-subtitle').textContent=registering?'Enter your details and verify your email with an OTP to create your account.':'Access your inspection dashboard, results, and reports.';
  document.querySelector('#forgot-row').hidden=registering;
  document.querySelector('#submit-button').innerHTML=registering?'<span>✦</span> Send Verification OTP':'<span>↪</span> Sign In';
  document.querySelector('#account-prompt').textContent=registering?'Already have an account?':'Don’t have an account?';
  document.querySelector('#register-toggle').textContent=registering?'Sign In':'Create an Account';
  password.autocomplete=registering?'new-password':'current-password';
  setNotice('');
}
document.querySelector('#register-toggle').addEventListener('click',()=>{registering=!registering;updateMode()});
backToAuthBtn.addEventListener('click',exitOtpStep);
qrSignInBtn?.addEventListener('click',startQrSignIn);
refreshQrBtn?.addEventListener('click',startQrSignIn);
closeQrBtn?.addEventListener('click',exitQrMode);
confirmQrBtn?.addEventListener('click',async()=>{
  confirmQrBtn.disabled=true;
  setNotice('Approving desktop sign-in…',true,qrApproveMessage);
  try{
    const res=await api('/api/auth/qr/approve',{method:'POST',body:{session_id:pendingQrSessionId,qr_code:pendingQrCode}});
    setNotice(res.message||'Desktop sign-in approved! You can return to your computer.',true,qrApproveMessage);
    history.replaceState({},'',location.pathname);
  }catch(error){
    setNotice(error.message,false,qrApproveMessage);
    if(String(error.message||'').toLowerCase().includes('session')){
      localStorage.removeItem('visionsort_token');
      setTimeout(()=>exitQrMode(),900);
    }
  }finally{confirmQrBtn.disabled=false}
});
cancelQrApproveBtn?.addEventListener('click',()=>{
  localStorage.removeItem('visionsort_token');
  exitQrMode();
});
document.querySelector('#toggle-password').addEventListener('click',event=>{
  const shown=password.type==='text';password.type=shown?'password':'text';
  event.currentTarget.setAttribute('aria-label',shown?'Show password':'Hide password');
  event.currentTarget.innerHTML=shown
    ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7Z"></path><circle cx="12" cy="12" r="3"></circle></svg>'
    : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="m3 3 18 18M10.6 5.1A10.5 10.5 0 0 1 12 5c6.5 0 10 7 10 7a16 16 0 0 1-3.1 4.2M6.2 6.2C3.5 8 2 12 2 12s3.5 7 10 7a10 10 0 0 0 4-.8"></path></svg>';
});
async function configureGoogle(){
  const slot=document.querySelector('#google-button-container');
  try{
    const config=await api('/api/auth/google/config',{auth:false});
    if(!config.enabled||!config.client_id){slot.textContent='Google sign-in requires GOOGLE_CLIENT_ID';slot.classList.add('unavailable');return}
    const gis=document.createElement('script');gis.src='https://accounts.google.com/gsi/client';gis.async=true;gis.defer=true;
    gis.onerror=()=>{slot.textContent='Google sign-in could not load. Check your connection.';slot.classList.add('unavailable')};
    gis.onload=()=>{
      if(!window.google?.accounts?.id){slot.textContent='Google sign-in is unavailable in this browser.';slot.classList.add('unavailable');return}
      slot.innerHTML='';slot.classList.add('ready');
      window.google.accounts.id.initialize({client_id:config.client_id,auto_select:false,callback:async response=>{
        if(!response.credential){setNotice('Google did not return a verified sign-in. Try again.');return}
        submit.disabled=true;
        try{const result=await api('/api/auth/google',{method:'POST',auth:false,body:JSON.stringify({credential:response.credential})});await finishAuth(result.access_token,message)}
        catch(error){setNotice(error.message)}finally{submit.disabled=false}
      }});
      window.google.accounts.id.renderButton(slot,{type:'standard',theme:'outline',size:'large',text:'continue_with',shape:'rectangular',width:Math.min(320,Math.max(220,Math.floor(slot.getBoundingClientRect().width)))});
    };
    document.head.append(gis);
  }catch(error){slot.textContent='Google sign-in unavailable: '+error.message;slot.classList.add('unavailable')}
}
configureGoogle();

form.addEventListener('submit',async event=>{
  event.preventDefault();setNotice('');
  if(!form.reportValidity())return;
  const fields=new FormData(form),email=String(fields.get('email')).trim().toLowerCase(),secret=String(fields.get('password'));
  submit.disabled=true;
  try{
    if(registering){
      if(!/[A-Z]/.test(secret)||!/[a-z]/.test(secret)||!/[0-9]/.test(secret)){setNotice('Use at least 8 characters with uppercase, lowercase, and a number.');return}
      const res=await api('/api/auth/register',{method:'POST',auth:false,body:JSON.stringify({name:String(fields.get('name')).trim(),email,password:secret})});
      enterOtpStep('REGISTER',email,res.message);
      return;
    }
    const res=await api('/api/auth/login',{method:'POST',auth:false,headers:{'Content-Type':'application/x-www-form-urlencoded'},body:new URLSearchParams({username:email,password:secret})});
    if(res.access_token){
      await finishAuth(res.access_token,message);
      return;
    }
    enterOtpStep('LOGIN',res.email||email,res.message);
  }catch(error){setNotice(error.message)}
  finally{submit.disabled=false}
});

otpForm.addEventListener('submit',async event=>{
  event.preventDefault();
  if(!pendingOtpState)return;
  const code=otpInput.value.trim();
  if(!/^\d{6}$/.test(code)){setNotice('Enter the 6-digit verification OTP.',false,otpMessage);return}
  verifyOtpBtn.disabled=true;
  setNotice('Verifying OTP…',true,otpMessage);
  try{
    const endpoint=pendingOtpState.purpose==='REGISTER'?'/api/auth/register/verify-otp':'/api/auth/login/verify-otp';
    const result=await api(endpoint,{method:'POST',auth:false,body:JSON.stringify({email:pendingOtpState.email,otp:code})});
    await finishAuth(result.access_token,otpMessage);
  }catch(error){setNotice(error.message,false,otpMessage)}
  finally{verifyOtpBtn.disabled=false}
});

resendOtpBtn.addEventListener('click',async()=>{
  if(!pendingOtpState)return;
  resendOtpBtn.disabled=true;
  try{
    const res=await api('/api/auth/otp/resend',{method:'POST',auth:false,body:JSON.stringify({email:pendingOtpState.email,purpose:pendingOtpState.purpose})});
    setNotice(res.message||'A new verification OTP has been sent.',true,otpMessage);
    startResendCooldown(30);
  }catch(error){
    setNotice(error.message,false,otpMessage);
    resendOtpBtn.disabled=false;
  }
});

if(isQrApprovalMode){
  if(localStorage.getItem('visionsort_token')){
    enterQrApproveScreen();
  }else{
    setNotice('Sign in on this device (or use Google) to approve the QR login request.',true);
  }
}
