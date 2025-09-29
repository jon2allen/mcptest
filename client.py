from fastmcp import Client
from google import genai
import asyncio

mcp_client = Client("aldi_receipts_mcp.py")
gemini_client = genai.Client()

async def main():    
    async with mcp_client:
        response = await gemini_client.aio.models.generate_content(
            model="gemini-2.5-pro",
            contents="list all receipts that are located in Durham.  review output filename, date, location, and  SUBTOTAL. print ones from May and April",
            config=genai.types.GenerateContentConfig(
                temperature=0,
                tools=[mcp_client.session],  # Pass the FastMCP client session
            ),
        )
        print(response.text)

#    await gemini_client.close()

if __name__ == "__main__":
    asyncio.run(main())

