MARKETPLACE LABEL MANAGER — PUBLIC HTTPS DEPLOYMENT

IMPORTANT
- Yeh package deployment-ready hai, lekin public URL tabhi milega jab aap ise apne hosting account par deploy karenge.
- Hosting ke liye Render.com ka simple route neeche diya hai. Account banana aur deploy approve karna aapko karna hoga.
- Hosted version mein PDF server par process hoti hai (local-only nahi). Uploads disk par save nahi kiye jaate by this app; processed output server memory mein temporarily rehta hai, download result link 20 minutes baad expire hota hai. Hosting provider ki standard infrastructure/logging policies phir bhi apply hoti hain. Customer data ke liye apni company ki privacy requirements check karein.
- Public app URL ko jiske paas link hoga woh khol sakta hai; is version mein login/password nahi hai. Business/private use ke liye access control add karna recommended hai.

RENDER PAR DEPLOY KARNE KE STEPS
1. https://github.com par sign in/create account karein.
2. New repository banayein: marketplace-label-manager (Private repository recommended).
3. Is ZIP ko apne computer par Extract karein.
4. Extracted folder ke saare files (web_app.py, marketplace_processor.py, processor.py, requirements.txt, render.yaml) GitHub repository ke root mein upload/commit karein. Folder ke andar ek aur nested folder na banayein.
5. https://render.com par sign in karein, GitHub connect karein.
6. Render dashboard > New + > Blueprint select karein, apni repository choose karein. Render root mein render.yaml read karega.
7. Deploy approve karein aur build complete hone dein.
8. Render aapko public URL dega, format: https://marketplace-label-manager.onrender.com (actual URL Render dashboard mein confirm karein; naam conflict ho toh URL alag ho sakta hai).
9. URL Chrome mein open karke Amazon, Flipkart, Meesho ke sample PDFs se test karein.

FEATURE RULES
- Label Cropper: Amazon / Flipkart / Meesho.
- Output: Label Only; Flipkart par Label + Invoice ke alag PDFs bhi download kar sakte hain.
- SKU + Quantity: sirf Amazon.
- AWB Paste: sirf Meesho.
- Original PDF overwrite nahi hoti.

LIMITATIONS / NOTES
- Render free instances idle hone par sleep kar sakti hain; first open/request ko start hone mein waqt lag sakta hai. Free plan availability/limits provider badal sakta hai.
- Yeh package public URL khud se create nahi kar sakta, kyunki hosting/GitHub account mein user authorization chahiye. Deployment ke baad Render ka assigned URL use karein.
- Dispatch se pehle output label aur barcode scanner se verify karein.


NEW - FLIPKART LABEL + INVOICE SEPARATE DOWNLOADS
Label Cropper mein Marketplace = Flipkart select karne par Output Format mein "Label + Invoice — separate cropped PDFs" option milega. Process hone ke baad result ke neeche do alag buttons aayenge: "Download Label" aur "Download Invoice". Dono buttons apni-apni PDF direct download karenge; ZIP download nahi hoga.

CONTENT PRESERVATION
Cropping ke alawa label aur invoice ke original text, layout, logo, barcode, QR code, amounts, addresses, signature aur artwork mein koi editing nahi hoti. Original PDF content ko rasterize ya redesign nahi kiya jata; sirf alag page regions crop kiye jate hain.
