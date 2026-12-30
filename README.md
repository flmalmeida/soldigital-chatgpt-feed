# Feed de produtos — Sol Digital

Feed de descoberta comercial da Sol Digital para ChatGPT, derivado do XML público da Loja Integrada. Não contém dados de clientes, custos, credenciais, números de pedidos nem informações internas.

- **Feed:** [soldigital-openai.jsonl.gz](https://raw.githubusercontent.com/flmalmeida/soldigital-chatgpt-feed/main/soldigital-openai.jsonl.gz)
- **Origem:** https://www.soldigital.com.br/xml/620da/googlemerchant.xml
- **Mercado:** Brasil, BRL; descoberta de produtos (sem checkout ou anúncios).
- **Geração:** python gerar_feed.py --output ./build
- **Especificação:** https://developers.openai.com/commerce/specs/file-upload/products

Cada SKU e variante tem seu próprio registro. As variantes são conferidas nas páginas públicas do produto; os preços são os anunciados no XML, não preços exclusivos para Pix. O arquivo é um snapshot completo, com disponibilidade, e não altera a Loja Integrada nem o Bling.

O procedimento foi desenvolvido para atualização a cada 6 horas no GitHub Actions. A aprovação da plataforma e a exibição no Brasil dependem da validação do feed pelo Business Hub.
