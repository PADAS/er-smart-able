# Carregar um conjunto de dados

Uma carga coloca uma área de conservação de um conjunto de dados em um site. Inicie-a pela página do conjunto de dados com **Carregar no EarthRanger**, na **Visão geral**, ou em **Cargas** na barra lateral, escolhendo a área de conservação, o site, o idioma dos rótulos, os modelos para carregar, o grupo (a lista de guarda-parques) do qual os guarda-parques são escolhidos e a categoria de eventos.

## Primeiro o plano, depois a confirmação

Toda carga começa como um **plano**: um ensaio que consulta o site mas não grava nada. Ele mostra o que a execução real criaria, atualizaria ou desativaria, as constatações em que ela pararia e as patrulhas que importaria. Leia-o e depois pressione **Confirmar e carregar**. Se o plano já mostra constatações bloqueantes, o botão diz onde a execução vai parar; mesmo assim a execução grava tudo o que vem antes desse ponto, então confirmar é a maneira normal de avançar.

## As quatro etapas

Uma execução percorre as etapas em ordem. Cada uma é idempotente: uma segunda execução a refaz sem prejuízo e alcança o que falta.

| Etapa | O que ela grava no EarthRanger |
|---|---|
| **Tipos de evento** | A categoria de eventos e um tipo de evento para cada categoria do SMART, com seus campos e suas listas de opções, a partir do modelo de dados (e do modelo configurável, se um foi escolhido). Os tipos existentes são atualizados, não duplicados. |
| **Preparação de patrulhas** | Os tipos de patrulha, os campos universais de patrulha, os sujeitos guarda-parques (um para cada funcionário do SMART que patrulhou), a participação deles no grupo da lista de guarda-parques e as opções de base. Tudo o que a API não consegue fazer vira uma constatação: equipes, ícones, permissões. |
| **Verificação prévia** | Não grava nada. Verifica se o site tem tudo de que as patrulhas precisam: tipos de patrulha, equipes, sujeitos, tipos de evento, campos. |
| **Patrulhas e incidentes** | As patrulhas em si, cada uma com suas pernas, seus membros, sua trilha e os eventos dos seus pontos de localização (waypoints), e os incidentes independentes, cada um como eventos fora de qualquer patrulha com suas fotos e seus documentos. Um livro de registro anota cada patrulha e cada incidente quando chegam, então uma execução pode ser retomada sem duplicar nada. |

## A regra de parada

Depois da preparação de patrulhas e depois da verificação prévia, a execução para se alguma constatação for **bloqueante**. O status da carga passa a `needs_attention` e as constatações dizem o que fazer. Nada do que já foi gravado é desfeito. Corrija o site e depois pressione **Continuar**: a execução começa de novo pela primeira etapa, o que é rápido porque tudo já está lá, e chega às patrulhas.

Os **avisos** nunca param uma execução. Eles registram algo que vale a pena saber, como uma categoria desativada ou um ponto de localização (waypoint) cujos eventos não podem ser agrupados.

As patrulhas que falham durante a importação não param as outras. No fim elas viram uma única constatação bloqueante que lista cada erro; **Continuar** tenta de novo só essas patrulhas.

## Grupo de guarda-parques {#load-roster}

O grupo de guarda-parques é o grupo de sujeitos do EarthRanger do qual os guarda-parques de uma patrulha são escolhidos. A carga cria um sujeito para cada funcionário do SMART que patrulhou e os adiciona a este grupo.

- **Deixe vazio** para usar o primeiro grupo listado em **Patrol configuration › member subject groups** no site.
- **Informe um grupo** para usar esse. Ele já deve existir no site: a carga não o cria.

Se nenhum for informado e a configuração de patrulhas do site não listar nenhum grupo, os guarda-parques são criados mesmo assim, e a página da carga mostra o passo para [colocá-los em um grupo](#finding-roster_group).

## Categoria de eventos {#load-category}

A categoria de eventos é a categoria do EarthRanger para onde vão os tipos de evento que esta carga cria. O padrão é `smart-<conservation area id>`, ou `SMART` em uma carga com um modelo configurável: o EarthRanger mostra a categoria como "SMART" seguido do nome do modelo. Uma carga cujo conjunto de tipos de evento tem um nome próprio, diferente do nome do modelo, recebe `smart-<event type set name>`. Quando o site já tem os tipos de evento desta carga, eles ficam na categoria em que estão e os novos se juntam a eles ali, seja qual for o valor digitado aqui. A página da carga informa essa categoria depois que o plano é feito.

## Várias áreas de conservação em um mesmo site {#load-sets}

As áreas de conservação que usam o mesmo modelo de dados compartilham os seus tipos de evento em um site, de modo que uma só consulta cobre todas.

- **Sem modelo configurável**, cada carga no site grava o mesmo grupo de tipos de evento e de listas de opções.
- **Com um modelo configurável**, as cargas com o mesmo nome de **grupo de tipos de evento** compartilham um só grupo. O nome é o do modelo configurável, a menos que você o altere. Dê outro nome para manter os tipos de evento de um modelo à parte dos de outro modelo com o mesmo nome. Dê um mesmo nome a dois modelos para reuni-los.
- **Com vários modelos** em uma carga, marque cada um em **Modelos para carregar**: o modelo de dados base e qualquer um dos modelos configuráveis da área. Cada modelo recebe seus próprios tipos de evento e sua própria categoria de eventos, e o plano mostra os tipos de evento de cada modelo sob o seu nome. Quando a carga tem patrulhas ou incidentes, **Registrar patrulhas e incidentes com** escolhe o único modelo com cujos tipos de evento eles são registrados. Dentro de uma carga, cada modelo configurável precisa de um nome de grupo próprio.

Uma carga só acrescenta a um grupo. Ela cria os tipos de evento e as opções de lista que faltam no site. O que ela faz com os que o site já tem depende da sua escolha (veja « Alterações feitas no site » abaixo). Nunca desativa uma opção nem um tipo de evento, e nunca move um tipo de evento para outra categoria. Por isso uma opção ou um tipo de evento removido do SMART continua ativo no site até que um administrador o desative ali.

Se o modelo desta área de conservação difere do que o site já tem sob o mesmo nome, o plano lista os tipos de evento que diferem, e avisa quando a carga adicionaria opções às listas do site.

Uma área de conservação carregada antes de os tipos de evento serem compartilhados mantém os seus próprios tipos de evento nesse site. A página da carga informa isso, e o nome do grupo não se aplica.

## Histórico por modelo {#load-history}

Quando uma carga tem um modelo configurável e patrulhas ou incidentes, **Registrar patrulhas e incidentes com** oferece **O modelo a que cada observação pertence**. É a opção inicial para um conjunto de dados extraído desde que o smart-able guarda o modelo de cada waypoint. Cada observação vai então para os tipos de evento de um modelo:

1. o modelo configurável que registrou o seu waypoint, quando esse modelo está marcado e tem a categoria. O SMART 8 registra o modelo; os waypoints mais antigos não indicam nenhum.
2. Caso contrário, o único modelo configurável marcado que tem a categoria.
3. Caso contrário, o modelo de dados base. O histórico por modelo carrega-o sempre, de modo que cada observação tem um tipo de evento para onde ir: a sua caixa fica marcada e bloqueada enquanto essa for a opção.

Uma categoria que dois modelos configuráveis marcados têm vai para o modelo de dados base, a menos que o waypoint indique um deles. Uma observação cujo waypoint indica um modelo que não está marcado fica de fora. Não vai para outro modelo.

**Histórico para carregar** lista, sob cada modelo marcado, as categorias que ele receberia e quantas observações cada uma tem. Desmarque uma categoria para deixar o seu histórico de fora; o tipo de evento é criado mesmo assim. Uma patrulha ou um incidente sem nenhuma observação para carregar não é criado, e o seu trajeto não é carregado. **Carregar as patrulhas sem observações** decide sobre as patrulhas que nunca tiveram nenhuma. As contagens do diálogo vêm do conjunto de dados. A tabela **Observações por modelo** do plano indica o que os tipos de evento do site dão a cada modelo, e o que fica de fora.

## Alterações feitas no site {#load-existing}

Depois de uma carga, um administrador pode alterar no site os tipos de evento migrados: adicionar um campo, renomear um tipo de evento, reescrever ou reordenar opções de lista, desativar uma. O formulário de carga pergunta o que uma carga posterior faz com os **tipos de evento que já estão no site**.

- **Deixá-los como estão** é o escolhido, a menos que você o altere. A carga não grava nada em um tipo de evento que o site tem: o nome, os campos e se está ativo permanecem. O mesmo vale para uma opção de lista: o texto, o lugar na lista e se está ativa permanecem. A carga continua criando os tipos de evento e as opções que faltam no site.
- **Atualizá-los a partir do SMART** substitui o nome e os campos de cada tipo de evento que difere do SMART. Escolha-o quando o próprio modelo de dados do SMART mudou e o site deve acompanhar. Um campo adicionado no site é removido.

O plano lista cada tipo de evento do site que difere do SMART, com os campos que só o site tem e os que só o SMART tem. Ele não consegue dizer que lado fez uma alteração. Leia a lista antes de executar uma carga que atualiza.

Quando uma carga deixa os tipos de evento como estão e o modelo desta área de conservação tem um campo que falta ao tipo de evento do site, o plano avisa você. Adicione o campo no site, ou refaça o plano com uma atualização.

Um site que ainda tem tipos de evento do SMART na forma antiga do EarthRanger (versão 1) é a exceção: escolha **Atualizá-los a partir do SMART** na primeira carga, para que a carga os converta. Uma carga que deixa os tipos de evento como estão não os converte, ignora os que têm o mesmo valor, e a verificação prévia indica então que esses tipos de evento faltam.

A escolha abrange os tipos de evento e as suas listas de opções. Os tipos de patrulha e os campos universais de patrulha são configurados como antes.

## Carregar parte de um conjunto de dados {#load-part}

**O que carregar**, na caixa de diálogo da carga, tem duas opções.

- **O modelo de dados, as patrulhas e os incidentes**, o padrão. Deixe **Patrulhas e incidentes de** e **até** vazios para carregar todas as patrulhas e todos os incidentes independentes, ou preencha um ou ambos para carregar só as patrulhas que começam nesses dias ou entre eles e os incidentes registrados nesses dias ou entre eles. As observações, as fotos e a trilha de uma patrulha vêm com ela; as observações, as fotos e os documentos de um incidente vêm com ele. As datas são as da própria área de conservação, como o SMART as registrou. Uma patrulha que o SMART guardou sem data de início fica fora de qualquer intervalo. Um intervalo restringe só as patrulhas e os incidentes: a carga ainda configura todo o modelo de dados, então os passos que ela pede a um administrador, como criar equipes, abrangem todas as equipes da área de conservação, inclusive as que só patrulhas antigas usaram.
- **Só o modelo de dados**: os tipos de evento, os tipos de patrulha e seus campos, os guarda-parques como sujeitos e a lista de guarda-parques. É o que uma equipe precisa para começar a patrulhar e registrar no EarthRanger sem trazer o histórico. A carga ainda para em tudo o que um administrador precisa fazer antes no site, como criar equipes.

Uma carga posterior no mesmo site pode ampliar o intervalo ou acrescentar as patrulhas e os incidentes. O que já foi importado é pulado. A página da carga e a página **Cargas** do conjunto de dados informam o que cada carga gravou, por exemplo "Só o modelo de dados" ou "Patrulhas e incidentes de 2023-01-01 a 2024-12-31".

## Um conjunto de dados feito de arquivos do modelo de dados {#load-model-only}

Uma carga de um conjunto de dados **Só o modelo de dados** tem uma única etapa, **Tipos de evento**. Ela cria os tipos de evento, suas opções de lista suspensa e a categoria de eventos, e nada mais: nada de tipos de patrulha, campos universais de patrulha, guarda-parques, escala ou patrulhas. A janela de carga não pergunta o que carregar, nem o grupo de guarda-parques nem as datas.

- Uma carga pode usar vários modelos: marque-os em **Modelos para carregar**. Seis modelos configuráveis podem ser uma só carga, cada um em seu próprio grupo de tipos de evento.
- Nada nos seus arquivos é alterado no caminho: os tipos de evento são criados a partir deles exatamente como você os enviou.
- Um backup completo ou uma exportação de Área de Conservação da mesma área, enviada depois, é um **novo conjunto de dados**. A carga dele no mesmo site encontra os mesmos tipos de evento, desde que o nome do **grupo de tipos de evento** e a categoria de eventos fiquem como estão. Com **Deixá-los como estão** ela os mantém e cria só o que falta; o plano dela lista os que diferem. Se alguém der a uma das duas cargas outro nome de grupo ou outra categoria, o plano mostra os tipos de evento como novos: é o sinal para parar e conferir.

## Execuções longas e continuação

Uma execução importa primeiro cada patrulha com suas observações e suas fotos, e depois as trilhas de cada patrulha. A barra de progresso mostra a fase em que ela está, a velocidade e o tempo restante nessa fase.

Quanto tempo uma execução leva depende da velocidade com que o site do EarthRanger grava, não do smart-able. Cada observação leva cerca de 0,8 segundo, e os pontos da trilha acrescentam um pouco, então uma área de conservação com 70.000 observações leva cerca de um dia. Duas cargas em dois sites diferentes rodam lado a lado em velocidade total; duas no mesmo site só atrasariam uma à outra.

Um trabalho do Cloud Run pode rodar por no máximo 24 horas, então, ao completar 22 horas de execução, o trabalho para de pegar patrulhas novas, termina a que está em andamento, salva o livro de registro e inicia uma nova execução de si mesmo. O status da carga é `continuing` enquanto isso acontece, e a página informa a continuação que está cronometrando. Nada se perde e nada é importado duas vezes. Uma carga pode continuar até dez vezes antes de ser marcada como falha; isso é muito mais do que qualquer conjunto de dados precisa.

Se um trabalho for encerrado à força, por uma queda do serviço por exemplo, ele não consegue informar. A carga mantém o último status até o bloqueio dela expirar, cerca de 25 horas depois do início do trabalho, e então a página oferece **Continuar**, que retoma a partir do livro de registro.

## Dar contas aos guarda-parques {#rangers-accounts}

A preparação de patrulhas cria um sujeito para cada funcionário do SMART que aparece em uma patrulha ou que continua empregado, e a importação coloca nele as patrulhas, as trilhas e os relatórios dessa pessoa. Um guarda-parque que depois use o EarthRanger Mobile precisa de uma conta de usuário **vinculada a esse sujeito**: as trilhas de um usuário vão para o sujeito vinculado a ele, e os eventos que ele relata o trazem como *reported by* (relatado por). Sem o vínculo, o primeiro login dele cria um segundo sujeito e o histórico se divide.

A seção **Guarda-parques** da página da carga, e a página **Associar guarda-parques** do conjunto de dados (que mostra a carga mais recente que chegou à preparação de patrulhas), listam cada uma dessas pessoas, com o nome exatamente como está no site, se a pessoa continua ativa no SMART e duas contagens de patrulhas: nas patrulhas que esta carga importa (o intervalo de datas dela, se houver) e em todo o conjunto de dados. Um guarda-parque que continua empregado e não tem patrulhas mostra 0, e uma carga só do modelo de dados, que não importa patrulhas, mostra só a contagem de todo o conjunto de dados. O arquivo CSV para download tem as mesmas linhas mais uma coluna de e-mail vazia.

Uma linha marcada *registro de funcionário excluído no SMART* é um membro de patrulha cujo registro de funcionário não existe mais; o sujeito dele é nomeado por um identificador. Ninguém pode entrar como ele, então ele não precisa de conta.

Para dar uma conta a um guarda-parque, na administração do Django abra **Users › add**, digite o nome como está listado e, no campo **linked subject**, escolha o sujeito dele por esse nome. Faça isso antes de ele entrar pela primeira vez. Hoje o vínculo só pode ser feito pelo lado do usuário, e só por um administrador.

Se as contas forem criadas de outra maneira, confira se o nome e o sobrenome do usuário coincidem exatamente com o nome do sujeito e se a configuração de sujeito do provedor de fonte ER Track é "use existing": o EarthRanger então vincula o sujeito no primeiro login do guarda-parque pela coincidência do nome. Um nome que difere por uma letra recebe em vez disso um sujeito novo e vazio.

## Planejar de novo e excluir

**Planejar de novo** roda um plano novo para uma carga planejada, parada, com falha ou concluída, por exemplo depois de corrigir o site, para ver o que falta. **Excluir esta carga** remove o registro que o smart-able guarda da carga, o livro de registro, o plano e o registro de atividade dela. Não remove nada do EarthRanger.

Só uma carga de uma dada área de conservação em um dado site pode estar ativa de cada vez. Iniciar outra é recusado até que a primeira termine ou pare.
