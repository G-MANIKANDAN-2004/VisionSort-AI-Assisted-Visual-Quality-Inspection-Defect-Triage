import {api} from '../shared/api.js';
const params=new URLSearchParams(location.search),token=params.get('token');
const form=document.querySelector('#recovery-form'),msg=document.querySelector('#recovery-message'),submit=document.querySelector('#recovery-submit');
const title=document.querySelector('#recovery-title'),subtitle=document.querySelector('#recovery-subtitle');
const emailField=document.querySelector('#email-field'),otpField=document.querySelector('#otp-field'),passwordField=document.querySelector('#password-field'),confirmField=document.querySelector('#confirm-field');
const emailInput=document.querySelector('#email'),otpInput=document.querySelector('#recovery-otp'),newPassword=document.querySelector('#new-password'),confirmPassword=document.querySelector('#confirm-password');
const otpActions=document.querySelector('#recovery-otp-actions'),resendBtn=document.querySelector('#resend-recovery-otp'),changeEmailBtn=document.querySelector('#change-recovery-email');

let stage=token?'token':'email';
let recoveryEmail='';
let cooldownTimer=null;

function showMessage(text,success=false){msg.textContent=text;msg.classList.toggle('success',success)}
function startCooldown(seconds=30){
  clearInterval(cooldownTimer);
  let left=seconds;
  resendBtn.disabled=true;
  resendBtn.textContent=`Resend OTP (${left}s)`;
  cooldownTimer=setInterval(()=>{
    left-=1;
    if(left<=0){clearInterval(cooldownTimer);resendBtn.disabled=false;resendBtn.textContent='Resend OTP';}
    else{resendBtn.textContent=`Resend OTP (${left}s)`;}
  },1000);
}
function enterOtpStage(email,notice){
  stage='otp';
  recoveryEmail=email;
  title.textContent='Verify OTP & Reset Password';
  subtitle.textContent=`Enter the 6-digit OTP sent to ${email} and choose a new password.`;
  emailField.hidden=true;emailInput.required=false;
  otpField.hidden=false;otpInput.required=true;otpInput.value='';
  passwordField.hidden=false;confirmField.hidden=false;
  newPassword.required=true;confirmPassword.required=true;
  otpActions.hidden=false;
  submit.textContent='Verify OTP & Update Password';
  showMessage(notice||'',true);
  startCooldown(30);
  otpInput.focus();
}
function resetToEmailStage(){
  clearInterval(cooldownTimer);
  stage='email';
  title.textContent='Forgot your password?';
  subtitle.textContent='Enter your registered email address and we’ll send a 6-digit verification OTP.';
  emailField.hidden=false;emailInput.required=true;
  otpField.hidden=true;otpInput.required=false;
  passwordField.hidden=true;confirmField.hidden=true;
  newPassword.required=false;confirmPassword.required=false;
  otpActions.hidden=true;
  submit.textContent='Send Verification OTP';
  showMessage('');
}

if(token){
  title.textContent='Create a new password';subtitle.textContent='Choose a strong password for your VisionSort account.';
  emailField.hidden=true;otpField.hidden=true;passwordField.hidden=false;confirmField.hidden=false;
  emailInput.required=false;otpInput.required=false;newPassword.required=true;confirmPassword.required=true;submit.textContent='Reset Password';
}else if(params.get('email')){
  emailInput.value=params.get('email');
}

changeEmailBtn?.addEventListener('click',resetToEmailStage);
resendBtn?.addEventListener('click',async()=>{
  if(!recoveryEmail)return;
  resendBtn.disabled=true;
  try{
    const result=await api('/api/auth/otp/resend',{method:'POST',auth:false,body:JSON.stringify({email:recoveryEmail,purpose:'PASSWORD_RESET'})});
    showMessage(result.message||'A new verification OTP has been sent.',true);
    startCooldown(30);
  }catch(error){showMessage(error.message);resendBtn.disabled=false;}
});

form.addEventListener('submit',async event=>{
  event.preventDefault();showMessage('');if(!form.reportValidity())return;
  submit.disabled=true;
  try{
    if(stage==='email'){
      const email=emailInput.value.trim().toLowerCase();
      const result=await api('/api/auth/forgot-password',{method:'POST',auth:false,body:JSON.stringify({email})});
      enterOtpStage(email,result.message||'If an active account uses that email, a verification OTP has been sent.');
    }else if(stage==='otp'){
      const otp=otpInput.value.trim();
      const value=newPassword.value;
      if(!/^\d{6}$/.test(otp)){showMessage('Enter the 6-digit verification OTP.');return}
      if(value!==confirmPassword.value){showMessage('The passwords do not match.');return}
      if(!/[A-Z]/.test(value)||!/[a-z]/.test(value)||!/[0-9]/.test(value)){showMessage('Use at least 8 characters with uppercase, lowercase, and a number.');return}
      const result=await api('/api/auth/reset-password',{method:'POST',auth:false,body:JSON.stringify({email:recoveryEmail,otp,new_password:value})});
      showMessage(result.message||'Password updated. Redirecting to sign in…',true);
      setTimeout(()=>location.href='../login/',1400);
    }else{
      const value=newPassword.value;
      if(value!==confirmPassword.value){showMessage('The passwords do not match.');return}
      if(!/[A-Z]/.test(value)||!/[a-z]/.test(value)||!/[0-9]/.test(value)){showMessage('Use at least 8 characters with uppercase, lowercase, and a number.');return}
      const result=await api('/api/auth/reset-password',{method:'POST',auth:false,body:JSON.stringify({token,new_password:value})});
      showMessage(result.message||'Password updated. Redirecting to sign in…',true);
      setTimeout(()=>location.href='../login/',1400);
    }
  }catch(error){showMessage(error.message)}finally{submit.disabled=false}
});
