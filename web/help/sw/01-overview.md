# Muhtasari

smart-able inachukua chelezo au faili iliyohamishwa (export) ya eneo la hifadhi la SMART, inatoa data zake (extract) ili uweze kuzivinjari hapa, na inaziingiza kwenye tovuti ya EarthRanger. Hatua, kwa mpangilio:

1. **Pakia** zip ya chelezo ya mfumo wa SMART, folda ya SMART Desktop iliyobanwa, au eneo la hifadhi lililohamishwa. Seti ya data ni mali yako; baadaye unaweza kuwashirikisha wenzako kutoka kwenye ukurasa wake.
2. **Utoaji wa data** ni kazi inayoendelea chinichini kwa dakika chache. Inasoma hifadhidata, inaandika tovuti inayoweza kuvinjariwa kwa kila eneo la hifadhi, na inachapisha kifurushi cha uhamishaji kwa kila moja. Orodha ya seti za data inajisasisha yenyewe wakati kazi inaendelea.
3. **Vinjari** data zilizotolewa kutoka kwenye ukurasa wa seti ya data (**Vinjari** kwenye **Muhtasari** wake, au mionekano iliyo chini ya **Data** kwenye upau wa pembeni): doria, vielekezi (waypoints), vielelezo, moduli data, na mambo ya kipekee ambayo utoaji uliyagundua.
4. **Sajili tovuti**: anwani ya seva (host) ya EarthRanger na tokeni ya API. Tokeni inahakikiwa kabla ya kuhifadhiwa. Angalia *Tovuti na tokeni*.
5. **Ingiza** eneo la hifadhi kwenye tovuti kutoka kwenye ukurasa wa seti ya data, kwenye **Muhtasari** wake, au chini ya **Uingizaji** kwenye upau wa pembeni. Uingizaji kwanza unatoa mpango wa kila kitu ambacho ungeandika; wewe unauthibitisha mpango, kisha utekelezaji unaandika. Pale ambapo tovuti inahitaji jambo ambalo ni mtu tu anayeweza kulifanya, utekelezaji unasimama na kukuambia ni nini. Angalia *Kuingiza seti ya data* na *Uingizaji unaposimama*.

Kila unachopakia, kutoa na kuingiza kinashirikishwa tu na watu unaowashirikisha. Timu ya usaidizi ya EarthRanger pia inaweza kuona seti za data na tovuti, ili kusaidia katika uhamishaji; haiwezi kuzibadilisha wala kuingiza data. Kufuta seti ya data kunafuta data zake zilizotolewa, vifurushi vyake na kumbukumbu zake za uingizaji; hakuondoi kamwe chochote kwenye EarthRanger.

Chelezo iliyopakiwa yenyewe inahifadhiwa kwa muda maalum (siku 30 kwenye programu ya mtandaoni), kisha inafutwa kiotomatiki. Ukurasa wa seti ya data unaonyesha tarehe, na mmiliki wa seti ya data anaweza kuifuta chelezo mapema. Data zilizotolewa haziathiriki: zinabaki hadi seti ya data itakapofutwa. Ili kutoa data tena baada ya chelezo kuondoka, ipakie tena kupitia kichupo cha **Chelezo** cha seti ya data. Hapo pia unaweza kupakia chelezo mpya zaidi ya hifadhidata ileile ya SMART: inachukua nafasi ya iliyohifadhiwa, na data za seti hiyo zinatolewa tena kutoka kwayo. Uingizaji ulioorodheshwa kwa seti ya data unabaki. Chelezo ikiwa bado imehifadhiwa, wewe na watu unaowashirikisha seti ya data mnaweza kuipakua kutoka kwenye kichupo cha **Chelezo**. Ni hifadhidata nzima ya SMART, pamoja na akaunti zake za watumiaji; shirikisha seti ya data na watu wanaoruhusiwa kuwa nayo tu. Timu ya usaidizi haiwezi kuipakua.

## Kutoka SMART: chelezo au faili iliyohamishwa {#upload-file}

Unahitaji faili moja tu, si zote tatu. Programu inakubali mojawapo ya hizi, kama faili moja ya `.zip`:

- **Eneo la hifadhi lililohamishwa (export).** Lina eneo moja la hifadhi. SMART inaliita `SMART_<area identifier>_<date>.bak.zip` (kitambulisho cha eneo, kisha tarehe).
- **Chelezo ya mfumo wa SMART.** SMART inaiita `SMART_<date>.bak.zip`. Ina kila eneo la hifadhi lililomo kwenye nakala hiyo ya SMART; utachagua baadaye lipi la kuingiza.
- **Folda ya SMART Desktop iliyobanwa (zip).** Bana folda nzima ambayo SMART Desktop inaendeshwa kutoka kwake, SMART Desktop ikiwa imefungwa. Tumia njia hii usipoweza kuendesha SMART ili kuhamisha eneo au kutengeneza chelezo.

Pakia `.zip` jinsi ilivyo. Usiibanue (unzip), na usipakie faili iliyo ndani yake.

## Kutoka SMART: faili za moduli data pekee {#model-only}

Ukiwa na kile tu ambacho «hamisha moduli data» ya SMART inatoa, huhitaji chelezo. Chagua **Faili za moduli data pekee** kwenye dirisha la kupakia, kisha toa **Msimbo wa eneo la hifadhi**: tumia msimbo ambao eneo hilo lina kwenye SMART, ili faili kamili iliyohamishwa ya eneo hilo, ukiipakia baadaye, ifike mahali pamoja. Kisha chagua `.xml` moja ya moduli data na `.xml` za moduli zilizosanidiwa kwa idadi yoyote, pamoja, au `.zip` moja yenye hizo zote.

Seti ya data inaonekana kama **Moduli data pekee**. Inaonyesha kichupo cha **Moduli data** tu: hakuna doria, vituo vya njia wala uchunguzi wa kuvinjari, wala wa kuingiza. **Pakua faili** inakurudishia faili kama ulivyozipakia. Aina ya seti ya data huwekwa inapoundwa: huwezi kupakia chelezo ndani yake, wala kupakia faili za moduli data kwenye seti ya data ya chelezo. Ili kupakia chelezo ya eneo hilo hilo, tengeneza seti mpya ya data. Tazama *Kuingiza seti ya data* kujua uingizaji wa seti hii hufanya nini.
