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
    val badgeNumber: String,
    val isAlcoholic: Boolean = true
) {
    companion object {
        fun getMenu(): List<Cocktail> = listOf(
            Cocktail(
                id = "destornillador",
                name = "Destornillador",
                subtitle = "Clásico dulce y frutal • 160 mL",
                profile = "Dulce • Frutal • Sin gas • 160 mL",
                ingredients = "40 mL Vodka, 120 mL Jugo de naranja",
                emoji = "🍊",
                accentColorHex = "#FF9F1C",
                recipeDetails = "• 40 mL Vodka\n• 120 mL Jugo de naranja\nTotal aprox.: 160 mL",
                badgeNumber = "#1",
                isAlcoholic = true
            ),
            Cocktail(
                id = "vodka_toronja_fizz",
                name = "Vodka Toronja Fizz",
                subtitle = "Refrescante y cítrico • 170 mL",
                profile = "Refrescante • Ácido • Con gas • 170 mL",
                ingredients = "40 mL Vodka, 120 mL Witi, 10 mL Limón",
                emoji = "🍹",
                accentColorHex = "#FF6B8B",
                recipeDetails = "• 40 mL Vodka\n• 120 mL Refresco de toronja (Witi)\n• 10 mL Jugo de limón\nTotal aprox.: 170 mL",
                badgeNumber = "#2",
                isAlcoholic = true
            ),
            Cocktail(
                id = "tropical_fizz",
                name = "Tropical Fizz",
                subtitle = "Equilibrado frutal con gas • 180 mL",
                profile = "Frutal • Dulce • Con gas • 180 mL",
                ingredients = "40 mL Vodka, 60 mL Naranja, 80 mL Witi",
                emoji = "🍸",
                accentColorHex = "#FF758F",
                recipeDetails = "• 40 mL Vodka\n• 60 mL Jugo de naranja\n• 80 mL Refresco de toronja (Witi)\nTotal aprox.: 180 mL",
                badgeNumber = "#3",
                isAlcoholic = true
            ),
            Cocktail(
                id = "orange_citrus",
                name = "Orange Citrus",
                subtitle = "Cítrico directo sin gas • 155 mL",
                profile = "Cítrico • Ligeramente ácido • Sin gas • 155 mL",
                ingredients = "40 mL Vodka, 100 mL Naranja, 15 mL Limón",
                emoji = "🍋",
                accentColorHex = "#FFD166",
                recipeDetails = "• 40 mL Vodka\n• 100 mL Jugo de naranja\n• 15 mL Jugo de limón\nTotal aprox.: 155 mL",
                badgeNumber = "#4",
                isAlcoholic = true
            ),
            Cocktail(
                id = "toronja_fresh",
                name = "Toronja Fresh",
                subtitle = "Mocktail refrescante sin alcohol • 165 mL",
                profile = "0% Alcohol • Refrescante • Ácido • 165 mL",
                ingredients = "150 mL Witi, 15 mL Jugo de limón",
                emoji = "🥤",
                accentColorHex = "#00FF88",
                recipeDetails = "• 150 mL Refresco de toronja (Witi)\n• 15 mL Jugo de limón\nTotal aprox.: 165 mL (Sin alcohol)",
                badgeNumber = "0% · #5",
                isAlcoholic = false
            ),
            Cocktail(
                id = "tropical_zero",
                name = "Tropical Zero",
                subtitle = "Mocktail dulce con gas • 180 mL",
                profile = "0% Alcohol • Dulce • Frutal • Con gas • 180 mL",
                ingredients = "80 mL Jugo de naranja, 100 mL Witi",
                emoji = "🧃",
                accentColorHex = "#2EC4B6",
                recipeDetails = "• 80 mL Jugo de naranja\n• 100 mL Refresco de toronja (Witi)\nTotal aprox.: 180 mL (Sin alcohol)",
                badgeNumber = "0% · #6",
                isAlcoholic = false
            ),
            Cocktail(
                id = "citrus_natural",
                name = "Citrus Natural",
                subtitle = "Mocktail cítrico sin gas • 160 mL",
                profile = "0% Alcohol • Frutal • Cítrico • Sin gas • 160 mL",
                ingredients = "150 mL Jugo de naranja, 10 mL Limón",
                emoji = "🍊",
                accentColorHex = "#A8E6CF",
                recipeDetails = "• 150 mL Jugo de naranja\n• 10 mL Jugo de limón\nTotal aprox.: 160 mL (Sin alcohol)",
                badgeNumber = "0% · #7",
                isAlcoholic = false
            )
        )
    }
}
