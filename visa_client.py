from fastmcp import Client
from google import genai
import asyncio

mcp_client = Client("aldi_receipts_mcp.py")
gemini_client = genai.Client()

async def main():    
    async with mcp_client:
        response = await gemini_client.aio.models.generate_content(
            model="gemini-2.5-flash-lite",
            contents="list all receipts that use a visa card.  review output filename, date, location, and  SUBTOTAL, plus the line where it says what type of card. print ones that use Visa",
            config=genai.types.GenerateContentConfig(
                temperature=0,
                tools=[mcp_client.session],  # Pass the FastMCP client session
            ),
        )
        print(response.text)

#    await gemini_client.close()

if __name__ == "__main__":
    asyncio.run(main())

