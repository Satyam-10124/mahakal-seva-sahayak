# WhatsApp Cloud API Message Templates (Hindi — `hi`)

Submit these 5 **Utility** templates in Meta WhatsApp Manager before going live on production WhatsApp Cloud API.
*(During local demo or when `WHATSAPP_TOKEN` is unset, messages are logged cleanly in dry-run or routed via Telegram fallback.)*

---

## 1. `seva_new_request_team` (Category: UTILITY, Language: `hi`)
```
🙏 नई सेवा अनुरोध: {{1}}, {{2}}, {{3}}, {{4}} व्यक्ति, 📞 {{5}}
```
- `{{1}}` = Bhakt Name
- `{{2}}` = Seva Name
- `{{3}}` = Date (`YYYY-MM-DD`)
- `{{4}}` = Persons
- `{{5}}` = Phone

## 2. `seva_new_callback_team` (Category: UTILITY, Language: `hi`)
```
📞 कॉलबैक: {{1}} — {{2}}
```
- `{{1}}` = Caller Phone
- `{{2}}` = Question Summary

## 3. `seva_confirmed_bhakt` (Category: UTILITY, Language: `hi`)
```
जय श्री महाकाल 🙏 {{1}} {{2}} के लिए आपका अनुरोध पक्का हुआ। {{3}}
```
- `{{1}}` = Seva Name
- `{{2}}` = Date (`YYYY-MM-DD`)
- `{{3}}` = Instructions / Dress Code / Documents

## 4. `seva_cancelled_bhakt` (Category: UTILITY, Language: `hi`)
```
क्षमा करें, {{1}} {{2}} उपलब्ध नहीं। कृपया पुनः संपर्क करें।
```
- `{{1}}` = Seva Name
- `{{2}}` = Date (`YYYY-MM-DD`)

## 5. `seva_daily_summary_team` (Category: UTILITY, Language: `hi`)
```
जय श्री महाकाल 🙏 आज का दैनिक सेवा सारांश: {{1}}
```
- `{{1}}` = Today's seva-wise counts, pending requests, and pending callbacks.
