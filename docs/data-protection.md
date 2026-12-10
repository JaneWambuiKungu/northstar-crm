# Northstar and the Kenya Data Protection Act, 2019

**Status:** working checklist prepared during the build, for CRAG's data
protection lead or legal adviser to confirm. It is not legal advice. Items
marked **CRAG** need a decision or document from CRAG; items marked
**Built** are already in Northstar.

Sources (read 10 December 2026): the Data Protection Act No. 24 of 2019;
ODPC [Guidance Note on Cross-border Data Transfers](https://www.odpc.go.ke/wp-content/uploads/2026/04/Guidance-Note-on-Cross-border-Data-Transfers.pdf)
(April 2026); ODPC [Data Controllers 360° Compliance Requirements](https://www.odpc.go.ke/wp-content/uploads/2025/07/Data-Controllers-360-Degrees-Compliance-Requirements.-Z-Card.pdf);
[Registration Regulations 2021](https://www.odpc.go.ke/wp-content/uploads/2024/03/THE-DATA-PROTECTION-REGISTRATION-OF-DATA-CONTROLLERS-AND-DATA-PROCESSORS-REGULATIONS-2021.pdf).

## 1. What personal data Northstar holds

| Data | Whose | Where in Northstar | Why (purpose) |
|---|---|---|---|
| Name, work email, Entra object ID, role | CRAG staff users | `app_user` | Sign-in and access control |
| Names of AMs and specialists | CRAG staff | `account_manager`, `specialist` | Who owns each deal |
| Who did what, when | CRAG staff | `activity_log`, `field_change`, `task` | The audit trail management asked for |
| Client organisation names, deal details | Client companies (mostly not personal data) | `account`, `opportunity` | Sales pipeline |
| Free text that may name client contact people | Client staff | descriptions, notes, task details | Sales work |
| Monitoring data: requests, errors | CRAG staff | Application Insights (IP addresses masked) | Keeping the service running |

Northstar holds no special categories of data (health, biometrics and so
on), no ID numbers and no payment data. Ask staff not to put contact
people's phone numbers or personal details in free-text fields unless
needed. **CRAG**: add that line to the user guide's "good practice".

## 2. Checklist

| # | Requirement | Status |
|---|---|---|
| 1 | **Registration with the ODPC** as a data controller. Mandatory at 10+ employees or Ksh 5M+ turnover; renew every 2 years; report significant changes within 14 days | **CRAG**: confirm CRAG's registration exists and covers "customer relationship management" and cloud hosting outside Kenya. If it doesn't, file the change within 14 days of go-live |
| 2 | **Lawful basis** for each purpose | **CRAG**: likely legitimate interest (running sales) and contract (employment) for staff data. Record it in CRAG's processing register |
| 3 | **Cross-border transfer.** Data is stored in Azure South Africa North, which is a transfer out of Kenya (Guidance §14) | **CRAG**: (a) record the basis: appropriate safeguards through Microsoft's Data Protection Addendum and Products and Services DPA, or legitimate interest (Guidance §8.3(c)); (b) keep the transfer record Reg 41(2) asks for: date, recipient (Microsoft Azure, South Africa North), justification, description of data; (c) keep evidence of safeguards *before* go-live (Guidance §13.4). The ODPC 360° card also mentions its Standard Contractual Clauses (2023): ask legal whether they're needed in addition to Microsoft's DPA |
| 4 | **Strategic-interest data must stay in Kenya** (Act s.50, Reg 26) | Not applicable on the face of it: Reg 26 lists civil registration, elections, public finance, protected computer systems, basic education and primary/secondary health care. A private sales CRM isn't among them. **CRAG**: confirm |
| 5 | **Data minimisation** | **Built**: only the fields the workbook had, plus who/when. Monitoring masks IP addresses |
| 6 | **Security of processing** | **Built**: Entra ID sign-in; role-based access tested on every route; HTTPS only (TLS 1.2+); strict browser security headers; CSRF protection; secrets only in Key Vault; database password and TLS required; read-only Power BI login; every change recorded; dependency vulnerability scan on every push; session timeout after 8 idle hours |
| 7 | **Data residency inside Azure** | **Built**: database, app, logs and backups in South Africa North. The monitoring library's own usage statistics to Microsoft are switched off |
| 8 | **Retention schedule** | **CRAG**: decide periods. Suggested: deals and activity for 7 years (aligns with tax record keeping), users deactivated not deleted while their history is needed, monitoring logs 30 days (configured), database backups 35 days (configured), exported Excel files deleted when no longer needed |
| 9 | **Data subject rights** (access, correction, deletion) | **Built** for correction (edit screens, logged). Access: `flask sql` or an export by an admin. Deletion of a person's details from free text is an admin task. **CRAG**: name who handles requests; see runbook §6 |
| 10 | **Breach notification**: to the ODPC within 72 hours of becoming aware where there's a real risk of harm; to affected people in writing within a reasonably practical period | **Built**: alerts and logs to detect. **CRAG**: incident response plan. Runbook §5 has the Northstar part |
| 11 | **DPIA** | Required for listed high-risk processing. The cross-border Guidance (§14.4) recommends one for cloud deployments with cross-border transfers. **CRAG**: do a short DPIA; this document and Lesson 10 cover most of its content |
| 12 | **Processor contract** with Microsoft (audit rights, deletion at termination, sub-processors) | **CRAG**: Microsoft's Product Terms and DPA apply to CRAG's Azure subscription. Keep a copy with the transfer record |
| 13 | **Transparency** to staff | **CRAG**: tell staff Northstar records who did what and when, and that data is hosted in South Africa (a line in the staff privacy notice or the launch email) |
| 14 | **Exports** | **Built**: exports follow the same access rules, carry a client-data notice, aren't cached, and each export is logged. **CRAG**: policy on where exported files may be stored |

## 3. Decisions to record before go-live

- [ ] Registration checked or updated (item 1)
- [ ] Transfer basis and record written (item 3)
- [ ] Retention periods agreed (item 8)
- [ ] Owner for data subject requests named (item 9)
- [ ] Short DPIA done (item 11)
- [ ] Staff told (item 13)
