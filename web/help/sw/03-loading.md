# Kuingiza seti ya data

Uingizaji unaweka eneo moja la hifadhi kutoka seti moja ya data kwenye tovuti moja. Uanzishe kutoka kwenye ukurasa wa seti ya data kwa **Ingiza kwenye EarthRanger**, kwenye **Muhtasari** wake, au chini ya **Uingizaji** kwenye upau wa pembeni, ukichagua eneo la hifadhi, tovuti, lugha ya lebo, moduli za kuingiza, kundi (orodha ya askari) ambamo askari wanachaguliwa, na kategoria ya matukio.

## Mpango kwanza, kisha thibitisha

Kila uingizaji unaanza kama **mpango**: jaribio linalowasiliana na tovuti lakini haliandiki chochote. Unaonyesha kile ambacho utekelezaji halisi ungeunda, kusasisha au kuzima, matokeo ambayo ungesimama kwayo, na doria ambazo ungeziingiza. Usome, kisha bonyeza **Thibitisha na uingize**. Kama mpango tayari unaonyesha matokeo yanayozuia, kitufe kinaeleza mahali utekelezaji utakaposimama; hata hivyo utekelezaji unaandika kila kitu kilicho kabla ya hapo, kwa hiyo kuthibitisha ndiyo njia ya kawaida ya kusonga mbele.

## Hatua nne

Utekelezaji unapitia hatua kwa mpangilio. Kila hatua inaweza kurudiwa bila madhara: utekelezaji wa pili unaifanya tena na kufikia kilichobaki.

| Hatua | Inachoandika kwenye EarthRanger |
|---|---|
| **Aina za matukio** | Kategoria ya matukio na aina moja ya tukio kwa kila kategoria ya SMART, pamoja na sehemu zake za kujaza na orodha zake za machaguo, kutoka kwenye moduli data (na modeli inayoweza kusanidiwa, kama ilichaguliwa). Aina zilizopo zinasasishwa, hazirudufishwi. |
| **Maandalizi ya doria** | Aina za doria, sehemu za jumla za kujaza za doria, wahusika askari (mmoja kwa kila mfanyakazi wa SMART aliyefanya doria), uanachama wao katika kundi la orodha ya askari, na machaguo ya vituo (stations). Chochote ambacho API haiwezi kufanya kinakuwa tokeo: timu, aikoni, ruhusa. |
| **Ukaguzi wa awali** | Hauandiki chochote. Unakagua kwamba tovuti ina kila kitu ambacho doria zinahitaji: aina za doria, timu, wahusika, aina za matukio, sehemu za kujaza. |
| **Doria na matukio huru** | Doria zenyewe, kila moja ikiwa na vituo vyake vya doria (legs), wanachama wake, alama yake na matukio kutoka kwenye vielekezi (waypoints) vyake, na matukio huru, kila moja likiwa matukio yasiyo ndani ya doria yoyote pamoja na picha na hati zake. Daftari la kumbukumbu linaandika kila doria na kila tukio huru linapofika, kwa hiyo utekelezaji unaweza kuendelezwa bila kurudufisha chochote. |

## Kanuni ya kusimama

Baada ya maandalizi ya doria na baada ya ukaguzi wa awali, utekelezaji unasimama kama tokeo lolote **linazuia**. Hali ya uingizaji inakuwa `needs_attention` na matokeo yanaeleza la kufanya. Hakuna kilichokwisha kuandikwa kinachotenduliwa. Rekebisha tovuti, kisha bonyeza **Endelea**: utekelezaji unaanza tena kutoka hatua ya kwanza, jambo ambalo ni la haraka kwa sababu kila kitu kipo tayari, na unafikia doria.

**Maonyo** hayasimamishi utekelezaji kamwe. Yanaweka kumbukumbu ya jambo linalofaa kujulikana, kama vile kategoria iliyoacha kutumika au kielekezi (waypoint) ambacho matukio yake hayawezi kuwekwa pamoja.

Doria zinazoshindwa wakati wa uingizaji hazisimamishi nyingine. Mwishoni zinakuwa tokeo moja linalozuia linaloorodhesha kila hitilafu; **Endelea** inajaribu tena doria hizo tu.

## Kundi la askari {#load-roster}

Kundi la askari ni kundi la wahusika la EarthRanger ambamo askari wa doria wanachaguliwa. Uingizaji unaunda mhusika mmoja kwa kila mfanyakazi wa SMART aliyefanya doria na kuwaongeza kwenye kundi hili.

- **Acha wazi** ili kutumia kundi la kwanza lililoorodheshwa chini ya **Patrol configuration › member subject groups** kwenye tovuti.
- **Taja kundi** ili kutumia hilo. Lazima liwe tayari lipo kwenye tovuti: uingizaji haliundi.

Ikiwa hakuna kundi lililotajwa na usanidi wa doria wa tovuti hauna kundi lolote, askari wanaundwa hata hivyo, na ukurasa wa uingizaji unakupa hatua ya [kuwaweka kwenye kundi](#finding-roster_group).

## Kategoria ya matukio {#load-category}

Kategoria ya matukio ni kategoria ya EarthRanger ambamo aina za matukio zinazoundwa na uingizaji huu zinawekwa. Chaguo-msingi ni `smart-<conservation area id>`, au `SMART` kwa uingizaji wenye moduli inayosanidika: EarthRanger inaonyesha kategoria kama "SMART" ikifuatiwa na jina la moduli. Uingizaji ambao seti yake ya aina za matukio ina jina lake yenyewe, tofauti na jina la moduli, unapata `smart-<event type set name>`. Tovuti ikiwa tayari ina aina za matukio za uingizaji huu, zinabaki katika kategoria zilimo na mpya zinajiunga nazo humo, bila kujali kilichoandikwa hapa. Ukurasa wa uingizaji unataja kategoria hiyo baada ya mpango kutengenezwa.

## Maeneo kadhaa ya hifadhi kwenye tovuti moja {#load-sets}

Maeneo ya hifadhi yanayotumia moduli data moja yanashiriki aina zake za matukio kwenye tovuti, kwa hiyo ulizo moja linayahusu yote.

- **Bila moduli inayosanidika**, kila uingizaji kwenye tovuti unaandika kundi lilelile la aina za matukio na orodha za machaguo.
- **Kwa moduli inayosanidika**, uingizaji wenye jina moja la **kundi la aina za matukio** unashiriki kundi moja. Jina hilo ni la moduli inayosanidika, isipokuwa ukilibadilisha. Lipe jina jingine ili kutenga aina za matukio za moduli moja na zile za moduli nyingine yenye jina hilohilo. Zipe moduli mbili jina moja ili kuziweka pamoja.
- **Kwa moduli kadhaa** katika uingizaji mmoja, weka alama kwenye kila moja chini ya **Moduli za kuingiza**: moduli data ya msingi, na moduli yoyote inayosanidika ya eneo hilo. Kila moduli inapata aina zake za matukio na kategoria yake ya matukio, na mpango unaonyesha aina za matukio za kila moduli chini ya jina lake. Uingizaji ukiwa na doria au matukio huru, **Rekodi doria na matukio huru kwa** huchagua moduli moja ambayo aina zake za matukio hutumika kuzirekodi. Ndani ya uingizaji mmoja, kila moduli inayosanidika inahitaji jina lake la kundi.

Uingizaji huongeza tu kwenye kundi. Unaunda aina za matukio na machaguo ya orodha ambayo tovuti haina. Unachofanya kwa zile ambazo tovuti tayari inazo kinategemea chaguo lako (tazama "Mabadiliko yaliyofanywa kwenye tovuti" hapa chini). Hauzimi kamwe chaguo wala aina ya tukio, na hauhamishi kamwe aina ya tukio kwenda kategoria nyingine. Kwa hiyo chaguo au aina ya tukio iliyoondolewa kwenye SMART inabaki amilifu kwenye tovuti hadi msimamizi aizime huko.

Ikiwa moduli ya eneo hili la hifadhi inatofautiana na kile ambacho tovuti tayari inacho chini ya jina hilohilo, mpango unaorodhesha aina za matukio zinazotofautiana, na unaonya pale uingizaji ungeongeza machaguo kwenye orodha za tovuti.

Eneo la hifadhi lililoingizwa kabla aina za matukio hazijaanza kushirikiwa linabaki na aina zake za matukio kwenye tovuti hiyo. Ukurasa wa uingizaji unasema hivyo, na jina la kundi halitumiki.

## Historia kwa moduli {#load-history}

Uingizaji ukiwa na moduli inayosanidika pamoja na doria au matukio huru, **Rekodi doria na matukio huru kwa** hutoa chaguo **Moduli ambayo kila kielelezo ni chake**. Ndilo chaguo la mwanzo kwa seti ya data iliyotolewa tangu smart-able ianze kuhifadhi moduli ya kila waypoint. Kila kielelezo basi huenda kwa aina za matukio za moduli moja:

1. moduli inayosanidika iliyorekodi waypoint yake, pale moduli hiyo imechaguliwa na ina kategoria hiyo. SMART 8 hurekodi moduli; waypoints za zamani hazitaji yoyote.
2. La sivyo, moduli pekee inayosanidika iliyochaguliwa yenye kategoria hiyo.
3. La sivyo, moduli data ya msingi. Historia kwa moduli huiingiza kila mara, ili kila kielelezo kiwe na aina ya matukio ya kwenda: kisanduku chake hubaki kimechaguliwa na kimefungwa maadamu hilo ndilo chaguo.

Kategoria iliyo katika moduli mbili zinazosanidika zilizochaguliwa huenda kwa moduli data ya msingi, isipokuwa waypoint itaje mojawapo. Kielelezo ambacho waypoint yake inataja moduli isiyochaguliwa huachwa. Hakiendi kwa moduli nyingine.

**Historia ya kuingiza** huorodhesha, chini ya kila moduli iliyochaguliwa, kategoria ambazo ingechukua na idadi ya vielelezo vya kila moja. Ondoa alama kwenye kategoria ili kuacha historia yake; aina yake ya matukio bado huundwa. Doria au tukio huru lisilobaki na kielelezo cha kuingiza haliundwi, na njia yake haiingizwi. **Ingiza doria zisizo na vielelezo** huamua kuhusu doria ambazo hazikuwahi kuwa na chochote. Hesabu zilizo kwenye kisanduku zinatoka kwenye seti ya data. Jedwali **Vielelezo kwa moduli** la mpango huonyesha kile ambacho aina za matukio za tovuti huipa kila moduli, na kilichoachwa.

## Mabadiliko yaliyofanywa kwenye tovuti {#load-existing}

Baada ya uingizaji, msimamizi anaweza kubadilisha kwenye tovuti aina za matukio zilizohamishwa: kuongeza sehemu ya kujaza, kubadilisha jina la aina ya tukio, kuandika upya au kupanga upya machaguo ya orodha, kuzima moja. Fomu ya uingizaji inauliza uingizaji wa baadaye ufanye nini na **aina za matukio ambazo tayari ziko kwenye tovuti**.

- **Ziache kama zilivyo** ndiyo iliyochaguliwa, isipokuwa ukiibadilisha. Uingizaji hauandiki chochote kwenye aina ya tukio ambayo tovuti inayo: jina lake, sehemu zake za kujaza na kama ni amilifu vinabaki. Vivyo hivyo kwa chaguo la orodha: maandishi yake, nafasi yake kwenye orodha na kama ni amilifu vinabaki. Uingizaji bado unaunda aina za matukio na machaguo ambayo tovuti haina.
- **Zisasishe kutoka SMART** inabadilisha jina na sehemu za kujaza za kila aina ya tukio inayotofautiana na SMART. Ichague pale moduli data ya SMART yenyewe ilipobadilika na tovuti inapaswa kuifuata. Sehemu ya kujaza iliyoongezwa kwenye tovuti inaondolewa.

Mpango unaorodhesha kila aina ya tukio ya tovuti inayotofautiana na SMART, pamoja na sehemu za kujaza zilizo kwenye tovuti pekee na zilizo kwenye SMART pekee. Hauwezi kusema ni upande upi uliofanya badiliko. Soma orodha hiyo kabla ya kuendesha uingizaji unaosasisha.

Pale uingizaji unapoziacha aina za matukio kama zilivyo na moduli ya eneo hili la hifadhi ina sehemu ya kujaza ambayo aina ya tukio ya tovuti haina, mpango unakuonya. Ongeza sehemu hiyo kwenye tovuti, au tengeneza mpango upya ukichagua kusasisha.

Tovuti ambayo bado ina aina za matukio za SMART katika muundo wa zamani wa EarthRanger (toleo la 1) ni tofauti: chagua **Zisasishe kutoka SMART** kwa uingizaji wake wa kwanza, ili uingizaji uzibadilishe. Uingizaji unaoziacha aina za matukio kama zilivyo hauzibadilishi, unaruka zile zenye thamani ileile, na ukaguzi wa awali kisha unaripoti kuwa aina hizo za matukio hazipo.

Chaguo hili linahusu aina za matukio na orodha zake za machaguo. Aina za doria na sehemu za jumla za kujaza za doria zinawekwa kama awali.

## Kuingiza sehemu ya seti ya data {#load-part}

**Cha kuingiza**, kwenye kisanduku cha mazungumzo cha uingizaji, ina machaguo mawili.

- **Moduli data, doria na matukio huru**, ambalo ndilo chaguo-msingi. Acha **Doria na matukio huru kuanzia** na **hadi** wazi ili kuingiza kila doria na kila tukio huru, au jaza moja au zote mbili ili kuingiza tu doria zinazoanza siku hizo au kati yake na matukio huru yaliyorekodiwa siku hizo au kati yake. Vielelezo, picha na alama ya doria vinakuja pamoja nayo; vielelezo, picha na hati za tukio huru vinakuja pamoja nalo. Tarehe ni za eneo la hifadhi lenyewe, jinsi SMART ilivyozirekodi. Doria ambayo SMART iliihifadhi bila tarehe ya kuanza inaachwa nje ya kipindi chochote. Kipindi kinapunguza doria na matukio huru tu: uingizaji bado unaweka moduli data nzima, kwa hiyo hatua unazomwomba msimamizi azifanye, kama kuunda timu, zinahusu kila timu ya eneo la hifadhi, zikiwemo timu zilizotumiwa na doria za zamani tu.
- **Moduli data pekee**: aina za matukio, aina za doria na sehemu zake za kujaza, askari wakiwa wahusika, na orodha ya askari. Hicho ndicho timu inachohitaji ili kuanza kufanya doria na kurekodi kwenye EarthRanger bila kuleta historia yake. Uingizaji bado unasimama kwenye jambo lolote ambalo msimamizi lazima alifanye kwanza kwenye tovuti, kama kuunda timu.

Uingizaji wa baadaye kwenye tovuti ileile unaweza kupanua kipindi au kuongeza doria na matukio huru. Chochote kilichokwisha kuingizwa kinarukwa. Ukurasa wa uingizaji na ukurasa wa **Uingizaji** wa seti ya data zinataja kile ambacho kila uingizaji uliandika, kwa mfano "Moduli data pekee" au "Doria na matukio huru kuanzia 2023-01-01 hadi 2024-12-31".

## Seti ya data iliyotengenezwa kwa faili za moduli data {#load-model-only}

Uingizaji wa seti ya data ya **Moduli data pekee** una hatua moja, **Aina za matukio**. Unaunda aina za matukio, chaguo zake za orodha na kategoria ya matukio, na hakuna kingine: hakuna aina za doria, sehemu za jumla za doria, askari, orodha ya doria wala doria. Dirisha la uingizaji halioulizi cha kuingiza, kundi la askari wala tarehe.

- Uingizaji mmoja unaweza kuchukua moduli kadhaa: ziwekee alama chini ya **Moduli za kuingiza**. Moduli sita zinazosanidika zinaweza kuwa uingizaji mmoja, kila moja katika kundi lake la aina za matukio.
- Hakuna kinachobadilishwa katika faili zako njiani: aina za matukio zinaundwa kutoka kwazo kama ulivyozipakia.
- Chelezo kamili au faili iliyohamishwa ya eneo la hifadhi la eneo hilo hilo, ukiipakia baadaye, ni **seti mpya ya data**. Uingizaji wake kwenye tovuti ile ile unapata aina zile zile za matukio, mradi jina la **kundi la aina za matukio** na kategoria ya matukio vibaki kama vilivyo. Kwa **Ziache kama zilivyo** inazihifadhi na kuunda tu zinazokosekana; mpango wake unaorodhesha zinazotofautiana. Mtu akitoa uingizaji mmoja jina jingine la kundi au kategoria nyingine, mpango unaonyesha aina za matukio kama mpya: hiyo ni ishara ya kusimama na kukagua.

## Utekelezaji mrefu na mwendelezo

Utekelezaji unaingiza kwanza kila doria pamoja na vielelezo vyake na picha zake, kisha alama za kila doria. Upau wa maendeleo unaonyesha awamu uliyomo, kasi yake, na muda uliobaki katika awamu hiyo.

Muda ambao utekelezaji unachukua unategemea kasi ya tovuti ya EarthRanger kuandika, si smart-able. Kila kielelezo kinachukua takriban sekunde 0.8, na nukta za alama zinaongeza kidogo, kwa hiyo eneo la hifadhi lenye vielelezo 70,000 linachukua takriban siku moja. Shughuli mbili za uingizaji kwenye tovuti mbili tofauti zinaendelea sambamba kwa kasi kamili; mbili kwenye tovuti moja zingepunguziana kasi tu.

Kazi ya Cloud Run inaweza kuendelea kwa saa 24 tu, kwa hiyo baada ya kufanya kazi kwa saa 22, kazi inaacha kuchukua doria mpya, inamaliza iliyo njiani, inahifadhi daftari lake la kumbukumbu, kisha inajianzisha upya katika utekelezaji mpya. Hali ya uingizaji ni `continuing` wakati hilo linatokea, na ukurasa unataja mwendelezo unaoupimia muda. Hakuna kinachopotea na hakuna kinachoingizwa mara mbili. Uingizaji unaweza kuendelea hadi mara kumi kabla ya kuwekwa alama ya kushindwa; hiyo ni zaidi sana ya kile ambacho seti yoyote ya data inahitaji.

Kazi ikikatizwa ghafla, kwa mfano kwa hitilafu ya huduma, haiwezi kutoa taarifa. Uingizaji unabaki na hali yake ya mwisho hadi muda wa kufuli yake (hold) uishe, takriban saa 25 baada ya kazi kuanza, kisha ukurasa unatoa **Endelea**, inayoendeleza kutoka kwenye daftari la kumbukumbu.

## Kuwapa askari akaunti {#rangers-accounts}

Maandalizi ya doria yanaunda mhusika mmoja kwa kila mfanyakazi wa SMART anayeonekana kwenye doria au ambaye bado ameajiriwa, na uingizaji unaweka doria zake, alama zake na ripoti zake kwa mhusika huyo. Askari atakayetumia EarthRanger Mobile baadaye anahitaji akaunti ya mtumiaji **iliyounganishwa na mhusika huyo**: alama za mtumiaji zinakwenda kwa mhusika aliyeunganishwa naye, na matukio anayoripoti yanamtaja kama *reported by* (imeripotiwa na). Bila muunganisho huo, kuingia kwake mara ya kwanza kunaunda mhusika wa pili na historia inagawanyika.

Sehemu ya **Askari** ya ukurasa wa uingizaji, na ukurasa wa **Oanisha askari** wa seti ya data (unaoonyesha uingizaji wa karibuni zaidi uliofikia maandalizi ya doria), vinaorodhesha kila mmoja wa watu hao, pamoja na jina jinsi lilivyo hasa kwenye tovuti, kama mtu huyo bado ni amilifu (active) kwenye SMART, na idadi mbili za doria: katika doria ambazo uingizaji huu unaziingiza (kipindi chake cha tarehe, kama kiliwekwa) na katika seti nzima ya data. Askari ambaye bado ameajiriwa na hana doria anaonyesha 0, na uingizaji wa moduli data pekee, ambao hauingizi doria, unaonyesha tu idadi ya seti nzima ya data. Faili ya CSV ya kupakua ina mistari ileile pamoja na safu tupu ya barua pepe.

Mstari wenye alama *rekodi ya mfanyakazi imefutwa kwenye SMART* ni mwanachama wa doria ambaye rekodi yake ya mfanyakazi haipo tena; mhusika wake amepewa jina la kitambulisho. Hakuna anayeweza kuingia kwa jina lake, kwa hiyo hahitaji akaunti.

Ili kumpa askari akaunti, kwenye usimamizi wa Django fungua **Users › add**, andika jina jinsi lilivyoorodheshwa, na kwenye sehemu ya **linked subject** chagua mhusika wake kwa jina hilo. Fanya hivi kabla hajaingia. Kwa sasa muunganisho unaweza kufanywa kutoka upande wa mtumiaji tu, na msimamizi pekee.

Kama akaunti zinaundwa kwa njia nyingine, hakikisha jina la kwanza na la mwisho la mtumiaji yanalingana kabisa na jina la mhusika na kwamba mpangilio wa subject wa source provider ya ER Track ni "use existing": EarthRanger kisha inamuunganisha mhusika askari anapoingia mara ya kwanza kwa kulinganisha jina. Jina linalotofautiana kwa herufi moja linapata mhusika mpya, mtupu, badala yake.

## Panga tena na futa

**Panga tena** inaendesha mpango mpya kwa uingizaji uliopangwa, uliosimama, ulioshindwa au uliokamilika, kwa mfano baada ya kurekebisha tovuti, ili kuona kilichobaki. **Futa uingizaji huu** inaondoa rekodi ya smart-able ya uingizaji huo, daftari lake la kumbukumbu, mpango wake na kumbukumbu zake. Haiondoi chochote kwenye EarthRanger.

Ni uingizaji mmoja tu wa eneo fulani la hifadhi kwenye tovuti fulani unaoweza kuwa unaendelea kwa wakati mmoja. Kuanzisha mwingine kunakataliwa hadi wa kwanza umalizike au usimame.
