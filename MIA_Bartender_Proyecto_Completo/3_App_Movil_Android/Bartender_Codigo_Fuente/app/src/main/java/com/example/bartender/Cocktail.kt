package com.example.bartender

data class Cocktail(
    val id: String,
    val name: String,
    val subtitle: String,
    val profile: String,
    val ingredients: String,
    val emoji: String,
    val accentColorHex: String,
    val recipeDetails: String,
    val badgeNumber: String
) {
    companion object {
        fun getMenu(): List<Cocktail> = listOf(
            Cocktail(
                id = "paloma",
                name = "Paloma",
                subtitle = "Clásico de Jalisco • 6.0 oz (180 mL)",
                profile = "Cítrico • Refrescante • 180 mL (6.0 oz)",
                ingredients = "1.5 oz Tequila, 4.0 oz Toronja Witi, 0.5 oz Limón",
                emoji = "🍹",
                accentColorHex = "#FF6B8B", // Rosa toronja
                recipeDetails = "• 45 mL (1.5 oz) Tequila blanco\n• 120 mL (4.0 oz) Refresco de toronja (Witi)\n• 15 mL (0.5 oz) Jugo de limón\nTotal aprox.: 180 mL (6.0 oz)",
                badgeNumber = "#1"
            ),
            Cocktail(
                id = "margarita",
                name = "Margarita con toronja",
                subtitle = "Firma cítrica de MIA • 4.7 oz (140 mL)",
                profile = "Aromático • Equilibrado • 140 mL (4.7 oz)",
                ingredients = "1.7 oz Tequila, 0.8 oz Licor naranja, 0.7 oz Limón, 1.5 oz Toronja",
                emoji = "🍸",
                accentColorHex = "#00FF88", // Verde lima neón
                recipeDetails = "• 50 mL (1.7 oz) Tequila blanco\n• 25 mL (0.8 oz) Licor de naranja\n• 20 mL (0.7 oz) Jugo de limón\n• 45 mL (1.5 oz) Refresco de toronja (Witi)\nTotal aprox.: 140 mL (4.7 oz)",
                badgeNumber = "#2"
            ),
            Cocktail(
                id = "tequila_citrus",
                name = "Tequila Citrus",
                subtitle = "Punch cítrico directo • 3.3 oz (100 mL)",
                profile = "Intenso • Seco • 100 mL (3.3 oz)",
                ingredients = "1.7 oz Tequila, 0.8 oz Limón, 0.8 oz Licor naranja",
                emoji = "🍋",
                accentColorHex = "#FFD166", // Amarillo cítrico
                recipeDetails = "• 50 mL (1.7 oz) Tequila blanco\n• 25 mL (0.8 oz) Jugo de limón\n• 25 mL (0.8 oz) Licor de naranja\nTotal aprox.: 100 mL (3.3 oz)",
                badgeNumber = "#3"
            ),
            Cocktail(
                id = "paloma_dulce",
                name = "Paloma Dulce",
                subtitle = "Suave y frutal (sin limón) • 6.3 oz (190 mL)",
                profile = "Dulce • Frutal • 190 mL (6.3 oz)",
                ingredients = "1.3 oz Tequila, 4.0 oz Toronja Witi, 1.0 oz Licor naranja",
                emoji = "💖",
                accentColorHex = "#FF758F", // Rosa frambuesa
                recipeDetails = "• 40 mL (1.3 oz) Tequila blanco\n• 120 mL (4.0 oz) Refresco de toronja (Witi)\n• 30 mL (1.0 oz) Licor de naranja\nTotal aprox.: 190 mL (6.3 oz)",
                badgeNumber = "#4"
            )
        )
    }
}
